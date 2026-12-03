export interface Query {
  text: string;
  values: unknown[];
}

const CLAIM = `
WITH claimed AS (
    INSERT INTO processed_updates (update_id)
    VALUES ($1)
    ON CONFLICT DO NOTHING
    RETURNING update_id
)`;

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
        'buy', $2, $3, $4, 0,
        (timezone('Europe/Istanbul', now()))::date,
        $5, 'button'
    WHERE EXISTS (SELECT 1 FROM claimed)
      AND EXISTS (
          SELECT 1 FROM signal_decisions
          WHERE signal_id = $5
            AND status IN ('pending', 'expired')
            AND (status = 'pending' OR decided_at > now() - interval '7 days')
      )
    RETURNING id
),
updated AS (
    UPDATE signal_decisions AS decision
    SET status = $6,
        quantity = $3,
        price = $4,
        decided_at = now(),
        transaction_id = inserted.id
    FROM inserted
    WHERE decision.signal_id = $5
    RETURNING decision.signal_id
),
cleared AS (
    DELETE FROM chat_state
    WHERE chat_id = $7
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
    WHERE signal_id = $2
      AND status IN ('pending', 'expired')
      AND (status = 'pending' OR decided_at > now() - interval '7 days')
      AND EXISTS (SELECT 1 FROM claimed)
    RETURNING signal_id
),
cleared AS (
    DELETE FROM chat_state
    WHERE chat_id = $3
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
buy AS (
    SELECT trade.id, trade.asset_id, trade.tx_date, trade.created_at
    FROM signal_decisions AS decision
    JOIN transactions AS trade ON trade.id = decision.transaction_id
    WHERE decision.signal_id = $2
      AND decision.status IN ('bought', 'bought_different')
      AND decision.decided_at > now() - interval '24 hours'
      AND EXISTS (SELECT 1 FROM claimed)
),
blocked AS (
    SELECT 1
    FROM buy
    JOIN transactions AS sell
      ON sell.asset_id = buy.asset_id
     AND sell.tx_type = 'sell'
     AND sell.is_cancelled = false
     AND (sell.tx_date, sell.created_at, sell.id)
         > (buy.tx_date, buy.created_at, buy.id)
),
undone AS (
    UPDATE transactions AS trade
    SET is_cancelled = true
    FROM buy
    WHERE trade.id = buy.id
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
    WHERE decision.signal_id = $2
      AND EXISTS (SELECT 1 FROM undone)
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
    SELECT $2, $3, $4::jsonb, now() + interval '10 minutes'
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
    WHERE chat_id = $2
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
WHERE d.signal_id = $1
`;
