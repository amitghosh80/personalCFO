"use client";

import { useState } from "react";
import type { Home, HomeInput } from "@/lib/types";

const FIELD_CLASS =
  "w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500";
const LABEL_CLASS = "block text-xs font-medium text-gray-500 mb-1";

function toInput(home?: Home): HomeInput {
  if (!home) {
    return {
      nickname: "",
      purchase_price: 0,
      purchase_date: "",
      down_payment: 0,
      closing_costs: 0,
      original_loan_amount: 0,
      interest_rate_pct: 0,
      loan_term_months: 360,
    };
  }
  return {
    nickname: home.nickname,
    purchase_price: home.purchase_price,
    purchase_date: home.purchase_date,
    down_payment: home.down_payment,
    closing_costs: home.closing_costs,
    original_loan_amount: home.original_loan_amount,
    interest_rate_pct: home.interest_rate_pct,
    loan_term_months: home.loan_term_months,
  };
}

export default function HomeForm({
  home,
  onSubmit,
  onCancel,
  submitLabel = "Save",
}: {
  home?: Home;
  onSubmit: (input: HomeInput) => Promise<void>;
  onCancel?: () => void;
  submitLabel?: string;
}) {
  const [input, setInput] = useState<HomeInput>(toInput(home));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = <K extends keyof HomeInput>(key: K, value: HomeInput[K]) =>
    setInput((prev) => ({ ...prev, [key]: value }));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await onSubmit(input);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save this home.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <label className={LABEL_CLASS}>Nickname</label>
        <input
          className={FIELD_CLASS}
          value={input.nickname}
          onChange={(e) => set("nickname", e.target.value)}
          placeholder="e.g. 123 Main St"
          required
        />
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className={LABEL_CLASS}>Purchase price</label>
          <input
            type="number"
            min={0}
            step="0.01"
            className={FIELD_CLASS}
            value={input.purchase_price || ""}
            onChange={(e) => set("purchase_price", Number(e.target.value))}
            required
          />
        </div>
        <div>
          <label className={LABEL_CLASS}>Purchase date</label>
          <input
            type="date"
            className={FIELD_CLASS}
            value={input.purchase_date}
            onChange={(e) => set("purchase_date", e.target.value)}
            required
          />
        </div>
        <div>
          <label className={LABEL_CLASS}>Down payment</label>
          <input
            type="number"
            min={0}
            step="0.01"
            className={FIELD_CLASS}
            value={input.down_payment || ""}
            onChange={(e) => set("down_payment", Number(e.target.value))}
            required
          />
        </div>
        <div>
          <label className={LABEL_CLASS}>Closing costs</label>
          <input
            type="number"
            min={0}
            step="0.01"
            className={FIELD_CLASS}
            value={input.closing_costs || ""}
            onChange={(e) => set("closing_costs", Number(e.target.value))}
          />
        </div>
        <div>
          <label className={LABEL_CLASS}>Original loan amount</label>
          <input
            type="number"
            min={0}
            step="0.01"
            className={FIELD_CLASS}
            value={input.original_loan_amount || ""}
            onChange={(e) => set("original_loan_amount", Number(e.target.value))}
            required
          />
        </div>
        <div>
          <label className={LABEL_CLASS}>Interest rate (%)</label>
          <input
            type="number"
            min={0}
            max={30}
            step="0.001"
            className={FIELD_CLASS}
            value={input.interest_rate_pct || ""}
            onChange={(e) => set("interest_rate_pct", Number(e.target.value))}
            required
          />
        </div>
        <div>
          <label className={LABEL_CLASS}>Loan term (months)</label>
          <input
            type="number"
            min={1}
            max={600}
            className={FIELD_CLASS}
            value={input.loan_term_months || ""}
            onChange={(e) => set("loan_term_months", Number(e.target.value))}
            required
          />
        </div>
      </div>

      {error && (
        <p className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-3">
          {error}
        </p>
      )}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={saving}
          className="rounded-xl bg-blue-600 px-4 py-3 text-white font-semibold hover:bg-blue-700 transition-colors disabled:opacity-40"
        >
          {saving ? "Saving…" : submitLabel}
        </button>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="rounded-xl bg-gray-100 hover:bg-gray-200 px-4 py-3 text-gray-700 transition-colors"
          >
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
