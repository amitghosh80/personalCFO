"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  deleteHome,
  getHome,
  getHomeEquityTimeline,
  getMortgageStatements,
  updateHome,
  updateMortgageStatement,
} from "@/lib/api";
import { formatUsd } from "@/lib/chartPalette";
import SectionCard from "@/components/SectionCard";
import HomeForm from "@/components/HomeForm";
import HomeValueCard from "@/components/HomeValueCard";
import HomeEquityChart from "@/components/HomeEquityChart";
import MortgageStatementUploader from "@/components/MortgageStatementUploader";
import type { Home, HomeEquityTimeline, HomeInput, MortgageStatement } from "@/lib/types";

function StatTile({
  label,
  value,
  tone,
  tooltip,
}: {
  label: string;
  value: string;
  tone?: "positive" | "negative";
  tooltip?: string;
}) {
  const toneClass = tone === "positive" ? "text-green-700" : tone === "negative" ? "text-red-600" : "text-gray-900";
  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4">
      <p className="text-xs font-medium text-gray-500">
        {label}
        {tooltip && (
          <span title={tooltip} className="ml-1 cursor-help text-gray-400">
            ⓘ
          </span>
        )}
      </p>
      <p className={`text-xl font-bold tabular-nums mt-1 ${toneClass}`}>{value}</p>
    </div>
  );
}

const STATEMENT_FIELD_CLASS =
  "w-24 rounded border border-gray-300 px-2 py-1 text-xs focus:border-blue-500 focus:outline-none";

function StatementRow({
  homeId,
  statement,
  onSaved,
}: {
  homeId: number;
  statement: MortgageStatement;
  onSaved: (updated: MortgageStatement) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(statement);
  const [saving, setSaving] = useState(false);
  const lowConfidence = statement.parse_confidence < 1;

  const handleSave = async () => {
    setSaving(true);
    try {
      const updated = await updateMortgageStatement(homeId, statement.id, {
        loan_balance: draft.loan_balance,
        principal_paid: draft.principal_paid,
        interest_paid: draft.interest_paid,
        escrow_paid: draft.escrow_paid,
        payment_amount: draft.payment_amount ?? undefined,
      });
      onSaved(updated);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  };

  if (editing) {
    return (
      <tr className="bg-amber-50">
        <td className="px-4 py-2 text-sm">{statement.statement_date}</td>
        <td className="px-4 py-2">
          <input
            type="number"
            className={STATEMENT_FIELD_CLASS}
            value={draft.loan_balance}
            onChange={(e) => setDraft({ ...draft, loan_balance: Number(e.target.value) })}
          />
        </td>
        <td className="px-4 py-2">
          <input
            type="number"
            className={STATEMENT_FIELD_CLASS}
            value={draft.principal_paid}
            onChange={(e) => setDraft({ ...draft, principal_paid: Number(e.target.value) })}
          />
        </td>
        <td className="px-4 py-2">
          <input
            type="number"
            className={STATEMENT_FIELD_CLASS}
            value={draft.interest_paid}
            onChange={(e) => setDraft({ ...draft, interest_paid: Number(e.target.value) })}
          />
        </td>
        <td className="px-4 py-2">
          <input
            type="number"
            className={STATEMENT_FIELD_CLASS}
            value={draft.escrow_paid}
            onChange={(e) => setDraft({ ...draft, escrow_paid: Number(e.target.value) })}
          />
        </td>
        <td className="px-4 py-2 text-right">
          <button
            onClick={handleSave}
            disabled={saving}
            className="text-xs font-semibold text-blue-600 hover:text-blue-800"
          >
            {saving ? "Saving…" : "Save"}
          </button>
          <button
            onClick={() => {
              setDraft(statement);
              setEditing(false);
            }}
            className="text-xs text-gray-400 hover:text-gray-600 ml-3"
          >
            Cancel
          </button>
        </td>
      </tr>
    );
  }

  return (
    <tr className={lowConfidence ? "bg-amber-50" : ""}>
      <td className="px-4 py-2 text-sm text-gray-700">
        {statement.statement_date}
        {lowConfidence && <span title="Some fields may need review"> ⚠️</span>}
      </td>
      <td className="px-4 py-2 text-sm tabular-nums">{formatUsd(statement.loan_balance)}</td>
      <td className="px-4 py-2 text-sm tabular-nums">{formatUsd(statement.principal_paid)}</td>
      <td className="px-4 py-2 text-sm tabular-nums">{formatUsd(statement.interest_paid)}</td>
      <td className="px-4 py-2 text-sm tabular-nums">{formatUsd(statement.escrow_paid)}</td>
      <td className="px-4 py-2 text-right">
        <button onClick={() => setEditing(true)} className="text-xs text-blue-600 hover:text-blue-800">
          Edit
        </button>
      </td>
    </tr>
  );
}

export default function HomeDashboard({ homeId }: { homeId: number }) {
  const router = useRouter();
  const [home, setHome] = useState<Home | null>(null);
  const [statements, setStatements] = useState<MortgageStatement[] | null>(null);
  const [timeline, setTimeline] = useState<HomeEquityTimeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editingHome, setEditingHome] = useState(false);

  const loadAll = () => {
    getHome(homeId).then(setHome).catch((e) => setError(e.message));
    getMortgageStatements(homeId).then(setStatements).catch(() => {});
    getHomeEquityTimeline(homeId).then(setTimeline).catch(() => {});
  };

  useEffect(loadAll, [homeId]);

  const handleUpdateHome = async (input: HomeInput) => {
    const updated = await updateHome(homeId, input);
    setHome(updated);
    setEditingHome(false);
  };

  const handleDelete = async () => {
    if (!confirm("Delete this home and all its mortgage statements and value estimates?")) return;
    await deleteHome(homeId);
    router.push("/home");
  };

  if (error) return <div className="text-red-600">{error}</div>;
  if (!home) return <div className="text-gray-500">Loading…</div>;

  const summary = timeline?.summary;

  return (
    <div>
      <div className="mb-6 flex items-start justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-gray-900 mb-1">{home.nickname}</h2>
          <p className="text-gray-500">
            Purchased {home.purchase_date} for {formatUsd(home.purchase_price)} ·{" "}
            {home.interest_rate_pct}% · {home.loan_term_months / 12}yr
          </p>
        </div>
        <div className="flex gap-2 shrink-0">
          <button
            onClick={() => setEditingHome((v) => !v)}
            className="rounded-lg bg-gray-100 hover:bg-gray-200 px-3 py-2 text-sm text-gray-700 transition-colors"
          >
            {editingHome ? "Close" : "Edit details"}
          </button>
          <button
            onClick={handleDelete}
            className="rounded-lg bg-red-50 hover:bg-red-100 px-3 py-2 text-sm text-red-600 transition-colors"
          >
            Delete
          </button>
        </div>
      </div>

      {editingHome && (
        <div className="mb-6 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
          <HomeForm home={home} onSubmit={handleUpdateHome} onCancel={() => setEditingHome(false)} />
        </div>
      )}

      {summary && (
        <SectionCard
          title="Equity Snapshot"
          description={`As of ${summary.as_of} · ${summary.statements_count} statement${summary.statements_count === 1 ? "" : "s"} uploaded`}
          accent="emerald"
        >
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
            <StatTile label="Home value" value={formatUsd(summary.home_value)} />
            <StatTile label="Loan balance" value={formatUsd(summary.loan_balance)} />
            <StatTile label="Equity" value={formatUsd(summary.equity)} tone={summary.equity >= 0 ? "positive" : "negative"} />
            <StatTile
              label="Net gain (vs. cash spent)"
              value={`${summary.net_gain >= 0 ? "+" : ""}${formatUsd(summary.net_gain)}${
                summary.roi_pct !== null ? ` (${summary.roi_pct.toFixed(1)}%)` : ""
              }`}
              tone={summary.net_gain >= 0 ? "positive" : "negative"}
              tooltip="Cash spent = down payment + closing costs + all interest and escrow/taxes/insurance paid to date. Principal paid isn't counted — it reduces your loan balance directly, which already shows up as equity."
            />
          </div>
          {!summary.has_value_estimate && (
            <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 mb-4">
              No current home value entered yet — the numbers above assume the home is still worth the
              purchase price. Add an estimate below for an accurate picture.
            </p>
          )}
          <HomeEquityChart points={timeline?.timeline ?? []} cashSpentBreakdown={summary.cash_spent_breakdown} />
        </SectionCard>
      )}

      <SectionCard
        title="Mortgage Statements"
        description="Upload a statement PDF each month to track interest, escrow, and loan balance over time."
        accent="blue"
      >
        <MortgageStatementUploader homeId={homeId} onUploaded={loadAll} />

        {statements && statements.length > 0 && (
          <div className="mt-5 rounded-xl border border-gray-200 overflow-hidden">
            <table className="w-full">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-2 text-left text-xs font-semibold text-gray-500">Statement date</th>
                  <th className="px-4 py-2 text-left text-xs font-semibold text-gray-500">Loan balance</th>
                  <th className="px-4 py-2 text-left text-xs font-semibold text-gray-500">Principal</th>
                  <th className="px-4 py-2 text-left text-xs font-semibold text-gray-500">Interest</th>
                  <th className="px-4 py-2 text-left text-xs font-semibold text-gray-500">Escrow</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {statements.map((s) => (
                  <StatementRow
                    key={s.id}
                    homeId={homeId}
                    statement={s}
                    onSaved={(updated) =>
                      setStatements((prev) => (prev ? prev.map((x) => (x.id === updated.id ? updated : x)) : prev))
                    }
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <SectionCard
        title="Home Value"
        description="Manual entry always works; automated lookups require RentCast to be configured."
        accent="violet"
      >
        <HomeValueCard
          homeId={homeId}
          currentValue={summary?.home_value ?? home.purchase_price}
          hasEstimate={summary?.has_value_estimate ?? false}
          onUpdated={loadAll}
        />
      </SectionCard>
    </div>
  );
}
