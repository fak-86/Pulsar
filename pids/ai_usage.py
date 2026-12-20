"""Taipei monthly budget. Reserve in one atomic write before making a paid request."""

import sqlite3
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from .ai_providers import MAX_OUTPUT, Provider, Unavailable
from .schema import iso, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_calls (
    id INTEGER PRIMARY KEY,
    called_at TEXT NOT NULL,
    month TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_nanos INTEGER NOT NULL,
    estimated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_calls_month ON ai_calls(month);
"""

_NANO = 1_000_000_000


def usage(db: sqlite3.Connection) -> dict:
    month = now().strftime("%Y-%m")
    row = db.execute(
        """SELECT count(*), coalesce(sum(input_tokens),0), coalesce(sum(output_tokens),0),
                  coalesce(sum(cost_nanos),0), coalesce(sum(estimated),0)
           FROM ai_calls WHERE month=?""",
        (month,),
    ).fetchone()
    return {
        "month": month,
        "calls": row[0],
        "input_tokens": row[1],
        "output_tokens": row[2],
        "cost_usd": row[3] / _NANO,
        "estimated_calls": row[4],
    }


@dataclass(frozen=True)
class Budget:
    limit: int
    prompt_price: Decimal
    completion_price: Decimal

    @classmethod
    def load(cls, settings: dict, provider: Provider) -> "Budget":
        """One monthly budget shared by every source; each source has its own prices."""
        if provider.local:
            return cls(0, Decimal(0), Decimal(0))
        limit = Decimal(str(settings.get("monthly_budget_usd", 0)))
        prompt, completion = (
            Decimal(str(p)) for p in (provider.input_price, provider.output_price)
        )
        if min(limit, prompt, completion) <= 0:
            raise Unavailable("使用雲端模型前，請設定每月預算與此來源每百萬輸入、輸出 Token 價格。")
        return cls(int(limit * _NANO), prompt, completion)

    def _cost(self, prompt: int, completion: int) -> int:
        nanos = (prompt * self.prompt_price + completion * self.completion_price) * 1000
        return int(nanos.to_integral_value(rounding=ROUND_CEILING))

    def reserve(self, db: sqlite3.Connection, provider: str, model: str, prompt: int) -> int:
        stamp = now()
        month = stamp.strftime("%Y-%m")
        cost = self._cost(prompt, MAX_OUTPUT)
        # Keep the predicate and the reservation in one statement, including across processes.
        cur = db.execute(
            """INSERT INTO ai_calls
               (called_at,month,provider,model,input_tokens,output_tokens,cost_nanos,estimated)
               SELECT ?,?,?,?,?,?,?,1
               WHERE ?=0 OR (SELECT coalesce(sum(cost_nanos),0) FROM ai_calls WHERE month=?)<=?""",
            (
                iso(stamp),
                month,
                provider,
                model,
                prompt,
                MAX_OUTPUT,
                cost,
                cost,
                month,
                self.limit - cost,
            ),
        )
        if cur.rowcount != 1:
            raise Unavailable("本月剩餘預算不足以保留此次模型費用。")
        return cur.lastrowid

    def settle(self, db: sqlite3.Connection, call: int, counts: tuple[int, int]) -> None:
        db.execute(
            """UPDATE ai_calls
               SET input_tokens=?, output_tokens=?, cost_nanos=?, estimated=0 WHERE id=?""",
            (*counts, self._cost(*counts), call),
        )
