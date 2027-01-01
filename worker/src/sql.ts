export interface Query {
  text: string;
  values: unknown[];
}

export interface SqlCatalogEntry {
  name: string;
  query: Query;
}

const CLAIM = `
WITH claimed AS (
    INSERT INTO processed_updates (update_id)
    VALUES ($1::bigint)
    ON CONFLICT DO NOTHING
    RETURNING update_id
)`;

export const REVISION_SQL = "SELECT version_num FROM alembic_version";

export const CHAT_STATE_SQL = `
SELECT state, payload, expires_at
FROM chat_state
WHERE chat_id = $1::bigint
`;

export const SLOT_STATE_SQL = `
SELECT status, dispatched_at
FROM run_slots
WHERE slot_key = $1::text
`;

/**
 * Satır dönerse tetiklenir. Bitmiş ("done") slot ve son 30 dakikada alınmış
 * ("running", Python claim_slot updated_at'i yazar) slot ezilmez: süren koşu
 * varken ikinci koşu başlamaz. 30 dakikadan eski "running" düşmüş sayılır.
 * updated_at NOT NULL; yine de NULL'da kilit kalmasın diye COALESCE.
 */
export const MARK_DISPATCHED_SQL = `
INSERT INTO run_slots (slot_key, status, dispatched_at, updated_at)
VALUES ($1::text, 'dispatched', now(), now())
ON CONFLICT (slot_key) DO UPDATE
SET status = 'dispatched', dispatched_at = now(), updated_at = now()
WHERE run_slots.status <> 'done'
  AND NOT (
      run_slots.status = 'running'
      AND COALESCE(run_slots.updated_at, '-infinity'::timestamptz) > now() - interval '30 minutes'
  )
RETURNING slot_key
`;

export const CLAIM_AUTH_WARNING_SQL = `
INSERT INTO run_slots (slot_key, status, dispatched_at, updated_at)
VALUES ($1::text, 'done', now(), now())
ON CONFLICT (slot_key) DO NOTHING
RETURNING slot_key
`;

export function claimOnly(updateId: number): Query {
  return {
    text: `${CLAIM}
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    false AS applied,
    false AS blocked`,
    values: [updateId],
  };
}

export function buyDecision(input: {
  updateId: number;
  assetId: number;
  quantity: string;
  price: string;
  signalId: number;
  status: "bought" | "bought_different";
  chatId: number;
}): Query {
  return {
    text: `${CLAIM},
inserted AS (
    INSERT INTO transactions (
        tx_type, asset_id, quantity, price, fee, tx_date, signal_id, source
    )
    SELECT
        'buy', $2::bigint, $3::numeric, $4::numeric, 0,
        (timezone('Europe/Istanbul', now()))::date,
        $5::bigint, 'button'
    WHERE EXISTS (SELECT 1 FROM claimed)
      AND EXISTS (
          SELECT 1 FROM signal_decisions
          WHERE signal_id = $5::bigint
            AND status IN ('pending', 'expired')
            AND (status = 'pending' OR decided_at > now() - interval '7 days')
      )
    RETURNING id
),
updated AS (
    UPDATE signal_decisions AS decision
    SET status = $6::varchar(24),
        quantity = $3::numeric,
        price = $4::numeric,
        decided_at = now(),
        transaction_id = inserted.id
    FROM inserted
    WHERE decision.signal_id = $5::bigint
    RETURNING decision.signal_id
),
cleared AS (
    DELETE FROM chat_state
    WHERE chat_id = $7::bigint
      AND EXISTS (SELECT 1 FROM updated)
    RETURNING chat_id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM updated) AS applied,
    false AS blocked`,
    values: [
      input.updateId,
      input.assetId,
      input.quantity,
      input.price,
      input.signalId,
      input.status,
      input.chatId,
    ],
  };
}

export function skipDecision(updateId: number, signalId: number, chatId: number): Query {
  return {
    text: `${CLAIM},
updated AS (
    UPDATE signal_decisions
    SET status = 'skipped',
        quantity = NULL,
        price = NULL,
        decided_at = now(),
        transaction_id = NULL
    WHERE signal_id = $2::bigint
      AND status IN ('pending', 'expired')
      AND (status = 'pending' OR decided_at > now() - interval '7 days')
      AND EXISTS (SELECT 1 FROM claimed)
    RETURNING signal_id
),
cleared AS (
    DELETE FROM chat_state
    WHERE chat_id = $3::bigint
      AND EXISTS (SELECT 1 FROM updated)
    RETURNING chat_id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM updated) AS applied,
    false AS blocked`,
    values: [updateId, signalId, chatId],
  };
}

export function undoDecision(updateId: number, signalId: number): Query {
  return {
    text: `${CLAIM},
target AS (
    SELECT
        decision.signal_id,
        decision.status,
        decision.transaction_id,
        trade.asset_id,
        trade.tx_date,
        trade.created_at
    FROM signal_decisions AS decision
    LEFT JOIN transactions AS trade
      ON trade.id = decision.transaction_id
     AND trade.is_cancelled = false
    WHERE decision.signal_id = $2::bigint
      AND decision.decided_at > now() - interval '24 hours'
      AND (
          decision.status = 'skipped'
          OR (
              decision.status IN ('bought', 'bought_different')
              AND trade.id IS NOT NULL
          )
      )
      AND EXISTS (SELECT 1 FROM claimed)
),
blocked AS (
    SELECT 1
    FROM target
    JOIN transactions AS sell
      ON sell.asset_id = target.asset_id
     AND sell.tx_type = 'sell'
     AND sell.is_cancelled = false
     AND (sell.tx_date, sell.created_at, sell.id)
         > (target.tx_date, target.created_at, target.transaction_id)
    WHERE target.status IN ('bought', 'bought_different')
),
undone AS (
    UPDATE transactions AS trade
    SET is_cancelled = true
    FROM target
    WHERE trade.id = target.transaction_id
      AND target.status IN ('bought', 'bought_different')
      AND NOT EXISTS (SELECT 1 FROM blocked)
    RETURNING trade.id
),
reopened AS (
    UPDATE signal_decisions AS decision
    SET status = 'pending',
        quantity = NULL,
        price = NULL,
        decided_at = NULL,
        transaction_id = NULL
    FROM target
    WHERE decision.signal_id = target.signal_id
      AND NOT EXISTS (SELECT 1 FROM blocked)
      AND (
          target.status = 'skipped'
          OR EXISTS (SELECT 1 FROM undone)
      )
    RETURNING decision.signal_id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM reopened) AS applied,
    EXISTS (SELECT 1 FROM blocked) AS blocked`,
    values: [updateId, signalId],
  };
}

export function saveChat(input: {
  updateId: number;
  chatId: number;
  state: string;
  payload: unknown;
}): Query {
  return {
    text: `${CLAIM},
saved AS (
    INSERT INTO chat_state (chat_id, state, payload, expires_at)
    SELECT $2::bigint, $3::varchar(32), $4::jsonb, now() + interval '10 minutes'
    WHERE EXISTS (SELECT 1 FROM claimed)
    ON CONFLICT (chat_id) DO UPDATE
    SET state = EXCLUDED.state,
        payload = EXCLUDED.payload,
        expires_at = EXCLUDED.expires_at
    RETURNING chat_id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM saved) AS applied,
    false AS blocked`,
    values: [input.updateId, input.chatId, input.state, JSON.stringify(input.payload)],
  };
}

export function clearChat(updateId: number, chatId: number): Query {
  return {
    text: `${CLAIM},
removed AS (
    DELETE FROM chat_state
    WHERE chat_id = $2::bigint
      AND EXISTS (SELECT 1 FROM claimed)
    RETURNING chat_id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM removed) AS applied,
    false AS blocked`,
    values: [updateId, chatId],
  };
}

export const DECISION_SQL = `
SELECT
    d.signal_id,
    d.status,
    d.quantity::text AS quantity,
    d.price::text AS price,
    d.decided_at,
    d.telegram_message_id,
    d.transaction_id,
    s.asset_id,
    s.price::text AS signal_price,
    s.suggested_quantity::text AS suggested_quantity,
    a.asset_type::text AS asset_type,
    a.symbol,
    (SELECT cash::text FROM v_cash) AS cash,
    EXISTS (
        SELECT 1
        FROM transactions AS sell
        JOIN transactions AS buy ON buy.id = d.transaction_id
        WHERE sell.asset_id = buy.asset_id
          AND sell.tx_type = 'sell'
          AND sell.is_cancelled = false
          AND (sell.tx_date, sell.created_at, sell.id)
              > (buy.tx_date, buy.created_at, buy.id)
    ) AS later_sale
FROM signal_decisions AS d
JOIN signals AS s ON s.id = d.signal_id
JOIN assets AS a ON a.id = s.asset_id
WHERE d.signal_id = $1::bigint
`;

export const POSITIONS_SQL = `
SELECT
    asset_id,
    symbol,
    asset_type,
    quantity::text AS quantity,
    avg_cost::text AS avg_cost,
    last_close::text AS last_close,
    last_close_date::text AS last_close_date,
    market_value::text AS market_value,
    unrealized_pnl::text AS unrealized_pnl,
    unrealized_pnl_pct::text AS unrealized_pnl_pct
FROM v_positions
ORDER BY symbol
`;

export const CASH_SQL = `SELECT cash::text AS cash FROM v_cash`;

export const POSITION_SQL = `
SELECT
    asset_id,
    symbol,
    asset_type,
    quantity::text AS quantity
FROM v_positions
WHERE asset_id = $1::bigint
`;

export const HELD_SQL = `
SELECT quantity::text AS quantity
FROM v_positions
WHERE asset_id = $1::bigint
`;

/** Kaçırdıklarım listesinde gösterilen satır sayısı. */
export const MISSED_LIMIT = 10;

/**
 * Kaçırdıklarım: tek ölçüm tanımı (giriş ertesi açılış, stop/gap, komisyon dahil).
 * Rakamlar Python'un paper_positions'a yazdığı alanlardır; ölçüm hesabı yapılmaz,
 * yalnız gösterim toplamları (numeric, kuruşuyla) burada alınır.
 * Toplamlar LIMIT'ten önce, bütün kaçırılanlar üzerinden:
 * - closed / open / diğer (giriş bekleyen, gölgesiz) sayıları; her satır tam bir gruba düşer.
 * - is_repeat: aynı varlıkta daha önceki KAÇIRILAN bir öneri, bu önerinin sinyal günü
 *   kapanışında hâlâ takipteydi (çıkışı yok ya da sinyal gününden sonra).
 * - entry_cost: giriş x lot x (1 + komisyon); girişi yoksa NULL.
 */
export const MISSED_LIST_SQL = `
WITH tracked AS (
    SELECT t.*, s.asset_id
    FROM v_signal_tracking AS t
    JOIN signals AS s ON s.id = t.signal_id
), missed AS (
    SELECT
        m.*,
        EXISTS (
            SELECT 1
            FROM tracked AS prev
            WHERE prev.asset_id = m.asset_id
              AND prev.decision_status IN ('skipped', 'expired')
              AND (prev.signal_date, prev.signal_id) < (m.signal_date, m.signal_id)
              AND prev.shadow_status IS NOT NULL
              AND (prev.exit_date IS NULL OR prev.exit_date > m.signal_date)
        ) AS is_repeat,
        m.entry_price * m.suggested_quantity * (1 + m.fee_rate) AS entry_cost,
        ROW_NUMBER() OVER (ORDER BY m.signal_date DESC, m.signal_id DESC) AS rn
    FROM tracked AS m
    WHERE m.decision_status IN ('skipped', 'expired')
)
SELECT
    signal_id,
    symbol,
    asset_type,
    signal_date::text AS signal_date,
    decision_status,
    shadow_status,
    exit_reason,
    exit_date::text AS exit_date,
    net_pnl_try::text AS net_pnl_try,
    net_return_pct::text AS net_return_pct,
    stop_distance_pct::text AS stop_distance_pct,
    is_repeat,
    COUNT(*) OVER () AS total_count,
    (SUM(net_pnl_try) OVER ())::text AS total_pnl,
    COUNT(*) FILTER (WHERE shadow_status = 'closed') OVER () AS closed_count,
    (SUM(net_pnl_try) FILTER (WHERE shadow_status = 'closed') OVER ())::text AS closed_pnl,
    COUNT(*) FILTER (WHERE shadow_status = 'open') OVER () AS open_count,
    COUNT(*) FILTER (WHERE shadow_status = 'open' AND net_pnl_try IS NULL) OVER () AS open_unpriced,
    (SUM(net_pnl_try) FILTER (WHERE shadow_status = 'open') OVER ())::text AS open_pnl,
    COUNT(*) FILTER (
        WHERE shadow_status IS DISTINCT FROM 'closed'
          AND shadow_status IS DISTINCT FROM 'open'
    ) OVER () AS waiting_count,
    COUNT(*) FILTER (WHERE is_repeat) OVER () AS repeat_count,
    (SUM(net_pnl_try) FILTER (WHERE NOT is_repeat) OVER ())::text AS unique_pnl,
    COUNT(*) FILTER (WHERE rn > ${MISSED_LIMIT}) OVER () AS hidden_count,
    (SUM(net_pnl_try) FILTER (WHERE rn > ${MISSED_LIMIT}) OVER ())::text AS hidden_pnl,
    COUNT(entry_cost) OVER () AS entry_count,
    (SUM(entry_cost) OVER ())::text AS entry_cost
FROM missed
ORDER BY rn
LIMIT ${MISSED_LIMIT}
`;

export const MISSED_DETAIL_SQL = `
SELECT
    signal_id,
    symbol,
    asset_type,
    decision_status,
    signal_date::text AS signal_date,
    signal_price::text AS signal_price,
    suggested_stop_price::text AS stop_price,
    shadow_status,
    entry_date::text AS entry_date,
    entry_price::text AS entry_price,
    exit_date::text AS exit_date,
    exit_reason,
    mark_date::text AS mark_date,
    mark_price::text AS mark_price,
    max_high::text AS max_high,
    min_low::text AS min_low,
    fee_rate::text AS fee_rate,
    net_return_pct::text AS net_return_pct,
    net_pnl_try::text AS net_pnl_try,
    benchmark_return_pct::text AS benchmark_return_pct,
    stop_distance_pct::text AS stop_distance_pct,
    scale_factor::text AS scale_factor,
    last_raw_close::text AS last_raw_close,
    last_raw_close_date::text AS last_raw_close_date
FROM v_signal_tracking
WHERE signal_id = $1::bigint
  AND decision_status IN ('skipped', 'expired')
`;

export const REPORT_SQL = `
SELECT total, bought, skipped, pending, expired
FROM v_signal_report
`;

export const ASSET_SEARCH_SQL = `
SELECT id, symbol, asset_type::text AS asset_type
FROM assets
WHERE is_active
  AND (
      upper(symbol) = upper($1::text)
      OR upper(replace(symbol, '.IS', '')) = upper($1::text)
      OR upper(split_part(symbol, '/', 1)) = upper($1::text)
      OR ($2::boolean AND asset_type = 'commodity')
      OR symbol ILIKE '%' || $1::text || '%'
  )
ORDER BY
    CASE
        WHEN upper(symbol) = upper($1::text) THEN 0
        WHEN upper(replace(symbol, '.IS', '')) = upper($1::text) THEN 1
        WHEN upper(split_part(symbol, '/', 1)) = upper($1::text) THEN 2
        WHEN $2::boolean AND asset_type = 'commodity' THEN 1
        ELSE 3
    END,
    symbol
LIMIT 8
`;

export function insertTrade(input: {
  updateId: number;
  txType: "buy" | "sell" | "deposit" | "withdraw";
  assetId: number | null;
  quantity: string;
  price: string;
  txDate: string;
  chatId: number;
  force: boolean;
}): Query {
  return {
    text: `${CLAIM},
held AS (
    SELECT COALESCE((SELECT quantity FROM v_positions WHERE asset_id = $3::bigint), 0) AS quantity
),
available_cash AS (
    SELECT (SELECT cash FROM v_cash) AS amount
),
inserted AS (
    INSERT INTO transactions (
        tx_type, asset_id, quantity, price, fee, tx_date, signal_id, source
    )
    SELECT
        $2::text, $3::bigint, $4::numeric, $5::numeric, 0, $6::date, NULL, 'manual'
    WHERE EXISTS (SELECT 1 FROM claimed)
      AND (
          $2::text <> 'sell'
          OR (SELECT quantity FROM held) >= $4::numeric
      )
      AND (
          $2::text <> 'buy'
          OR $8::boolean
          OR (SELECT amount FROM available_cash) IS NULL
          OR (SELECT amount FROM available_cash) >= $4::numeric * $5::numeric
      )
    RETURNING id
),
cleared AS (
    DELETE FROM chat_state
    WHERE chat_id = $7::bigint
      AND EXISTS (SELECT 1 FROM claimed)
    RETURNING chat_id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM inserted) AS applied,
    CASE
        WHEN NOT EXISTS (SELECT 1 FROM claimed) THEN NULL
        WHEN EXISTS (SELECT 1 FROM inserted) THEN NULL
        WHEN $2::text = 'sell' AND (SELECT quantity FROM held) < $4::numeric THEN 'oversell'
        WHEN $2::text = 'buy'
             AND NOT $8::boolean
             AND (SELECT amount FROM available_cash) IS NOT NULL
             AND (SELECT amount FROM available_cash) < $4::numeric * $5::numeric THEN 'cash'
        ELSE 'rejected'
    END AS reason`,
    values: [
      input.updateId,
      input.txType,
      input.assetId,
      input.quantity,
      input.price,
      input.txDate,
      input.chatId,
      input.force,
    ],
  };
}

/**
 * "Tutuyorum": stop uyarısını o günden itibaren 5 seans susturur (seans sayımı
 * Python'da). Yalnız 'stop' satırı ve henüz susturulmamışsa yazar.
 */
export function holdAlert(updateId: number, alertId: number, today: string): Query {
  return {
    text: `${CLAIM},
target AS (
    SELECT sa.id, sa.asset_id, a.symbol, a.asset_type::text AS asset_type
    FROM stop_alerts sa
    JOIN assets a ON a.id = sa.asset_id
    WHERE sa.id = $2::bigint AND sa.kind = 'stop'
),
updated AS (
    UPDATE stop_alerts
    SET snoozed_on = $3::date, snoozed_update_id = $1::bigint
    WHERE id = $2::bigint
      AND kind = 'stop'
      AND snoozed_on IS NULL
      AND EXISTS (SELECT 1 FROM claimed)
    RETURNING id
)
SELECT
    EXISTS (SELECT 1 FROM claimed) AS claimed,
    EXISTS (SELECT 1 FROM updated) AS applied,
    EXISTS (SELECT 1 FROM target) AS found,
    (SELECT asset_id FROM target) AS asset_id,
    (SELECT symbol FROM target) AS symbol,
    (SELECT asset_type FROM target) AS asset_type`,
    values: [updateId, alertId, today],
  };
}

export function workerSqlCatalog(): SqlCatalogEntry[] {
  return [
    { name: "REVISION_SQL", query: { text: REVISION_SQL, values: [] } },
    { name: "CHAT_STATE_SQL", query: { text: CHAT_STATE_SQL, values: [1] } },
    { name: "SLOT_STATE_SQL", query: { text: SLOT_STATE_SQL, values: ["bist 2026-12-15 18:30"] } },
    { name: "MARK_DISPATCHED_SQL", query: { text: MARK_DISPATCHED_SQL, values: ["bist 2026-12-15 18:30"] } },
    { name: "CLAIM_AUTH_WARNING_SQL", query: { text: CLAIM_AUTH_WARNING_SQL, values: ["github-auth 2026-12-15"] } },
    { name: "claimOnly", query: claimOnly(1) },
    {
      name: "buyDecision",
      query: buyDecision({
        updateId: 1,
        assetId: 1,
        quantity: "10",
        price: "50",
        signalId: 1,
        status: "bought",
        chatId: 1,
      }),
    },
    { name: "skipDecision", query: skipDecision(1, 1, 1) },
    { name: "undoDecision", query: undoDecision(1, 1) },
    { name: "holdAlert", query: holdAlert(1, 1, "2026-12-21") },
    {
      name: "saveChat",
      query: saveChat({
        updateId: 1,
        chatId: 1,
        state: "manual_amount",
        payload: { kind: "deposit" },
      }),
    },
    { name: "clearChat", query: clearChat(1, 1) },
    { name: "DECISION_SQL", query: { text: DECISION_SQL, values: [1] } },
    { name: "POSITIONS_SQL", query: { text: POSITIONS_SQL, values: [] } },
    { name: "CASH_SQL", query: { text: CASH_SQL, values: [] } },
    { name: "POSITION_SQL", query: { text: POSITION_SQL, values: [1] } },
    { name: "HELD_SQL", query: { text: HELD_SQL, values: [1] } },
    { name: "MISSED_LIST_SQL", query: { text: MISSED_LIST_SQL, values: [] } },
    { name: "MISSED_DETAIL_SQL", query: { text: MISSED_DETAIL_SQL, values: [1] } },
    { name: "REPORT_SQL", query: { text: REPORT_SQL, values: [] } },
    { name: "ASSET_SEARCH_SQL", query: { text: ASSET_SEARCH_SQL, values: ["AHGAZ", false] } },
    {
      name: "insertTrade",
      query: insertTrade({
        updateId: 1,
        txType: "deposit",
        assetId: null,
        quantity: "13000",
        price: "1",
        txDate: "2026-12-15",
        chatId: 1,
        force: false,
      }),
    },
  ];
}
