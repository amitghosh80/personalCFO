"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { acceptRecommendation, deleteGoal, dismissRecommendation, getRecommendations } from "@/lib/api";
import { track } from "@/lib/track";
import SectionCard from "@/components/SectionCard";
import type {
  SavingsGoalTracking,
  SavingsRecommendation,
  SavingsRecommendationsResponse,
} from "@/lib/types";

const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function monthLabel(ym: string): string {
  const month = parseInt(ym.split("-")[1], 10);
  return MONTH_NAMES[month - 1] ?? ym;
}

const CONFIDENCE_LABEL: Record<string, string> = { high: "High", medium: "Medium", low: "Low" };
const STATE_LABEL: Record<string, string> = {
  waiting: "Waiting",
  met: "Met",
  partly_there: "Partly there",
  no_change: "No change yet",
};

function RecommendationCard({
  rec,
  onAccept,
  onDismiss,
}: {
  rec: SavingsRecommendation;
  onAccept: (key: string) => void;
  onDismiss: (key: string) => void;
}) {
  const router = useRouter();

  useEffect(() => {
    track("savings_card_viewed", { key: rec.key });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rec.key]);

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 flex flex-col">
      <p className="text-sm font-semibold text-gray-900 mb-1">{rec.title}</p>
      <p className="text-xs text-gray-500 flex-1">{rec.explanation}</p>
      {rec.grocery_context && (
        <p className="text-[11px] text-gray-400 mt-2">{rec.grocery_context.note}</p>
      )}
      <p className="text-[11px] text-gray-400 mt-2">
        Based on {rec.supporting_transactions.length} transactions
        {rec.period ? `, ${monthLabel(rec.period.start)}–${monthLabel(rec.period.end)}` : ""}
        {" · "}
        {CONFIDENCE_LABEL[rec.confidence_label] ?? rec.confidence_label} confidence
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3 text-xs font-medium">
        <button onClick={() => onAccept(rec.key)} className="text-blue-600 hover:text-blue-700">
          I&rsquo;ll try this
        </button>
        <button onClick={() => onDismiss(rec.key)} className="text-gray-500 hover:text-gray-700">
          Not for me
        </button>
        <span className="text-gray-300">·</span>
        <button
          onClick={() => router.push(`/chat?q=${encodeURIComponent("How can I cut my spending?")}`)}
          className="inline-flex items-center gap-1.5 text-blue-600 hover:text-blue-700"
        >
          <img src="/askcfo-icon.png" alt="" className="h-4 w-4 shrink-0 rounded-sm" />
          Ask CFO →
        </button>
      </div>
    </div>
  );
}

function GoalTrackerCard({ goal, onStop }: { goal: SavingsGoalTracking; onStop: (id: number) => void }) {
  useEffect(() => {
    track("savings_goal_state_viewed", { key: goal.key, state: goal.state });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goal.key, goal.state]);

  const title = goal.snapshot?.title ?? goal.key;
  const nextMonth = goal.tracked_months.find((m) => !goal.measured.some((meas) => meas.month === m));

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 flex flex-col">
      <p className="text-sm font-semibold text-gray-900 mb-1">{title}</p>
      {goal.state === "waiting" ? (
        <p className="text-xs text-gray-500 flex-1">
          Target: ${goal.target_monthly.toFixed(2)}/month. First result:{" "}
          {nextMonth ? monthLabel(nextMonth) : "soon"}, once you import that month&rsquo;s statements.
        </p>
      ) : (
        <div className="text-xs text-gray-500 flex-1 space-y-1">
          <p>Target: ${goal.target_monthly.toFixed(2)}/month.</p>
          {goal.measured.map((m) => (
            <p key={m.month}>
              {monthLabel(m.month)}: ${m.actual_monthly.toFixed(2)} — {STATE_LABEL[m.state] ?? m.state}
            </p>
          ))}
        </div>
      )}
      <button
        onClick={() => onStop(goal.id)}
        className="mt-3 text-xs font-medium text-gray-500 hover:text-gray-700 text-left"
      >
        Stop tracking
      </button>
    </div>
  );
}

export default function WaysToSpendLess() {
  const [data, setData] = useState<SavingsRecommendationsResponse | null>(null);
  const [undo, setUndo] = useState<{ id: number; key: string } | null>(null);

  const refresh = () => {
    getRecommendations()
      .then(setData)
      .catch(() => setData(null));
  };

  useEffect(() => {
    refresh();
  }, []);

  useEffect(() => {
    if (data && data.status !== "disabled") track("savings_section_viewed", { status: data.status });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.status]);

  if (!data || data.status === "disabled") return null;

  const handleAccept = async (key: string) => {
    try {
      await acceptRecommendation(key);
      track("savings_card_accepted", { key });
    } finally {
      // Refresh either way — a 409 (stale suggestion) means reality moved on
      // since the card was shown, so re-fetching is the correct recovery.
      refresh();
    }
  };

  const handleDismiss = async (key: string) => {
    const row = await dismissRecommendation(key);
    track("savings_card_dismissed", { key });
    setUndo({ id: row.id, key: row.key });
    refresh();
  };

  const handleUndo = async () => {
    if (!undo) return;
    await deleteGoal(undo.id);
    track("savings_dismiss_undo", { key: undo.key });
    setUndo(null);
    refresh();
  };

  const handleStop = async (goalId: number) => {
    await deleteGoal(goalId);
    refresh();
  };

  const hasCards = data.recommendations.length > 0 || data.goals.length > 0;

  return (
    <SectionCard
      title="Ways to spend less"
      description="Specific, evidence-backed suggestions from your own spending."
      accent="amber"
    >
      {data.status === "insufficient_data" && (
        <p className="text-sm text-gray-500">
          Import {data.months_needed} more complete month{data.months_needed === 1 ? "" : "s"} to get
          savings suggestions.
        </p>
      )}
      {data.status === "needs_review" && (
        <p className="text-sm text-gray-500">
          Some spending needs review before we can suggest savings —{" "}
          <a href="/uncategorized" className="text-blue-600 hover:text-blue-700">
            check the Review Queue
          </a>
          .
        </p>
      )}
      {data.status === "none_found" && !hasCards && (
        <p className="text-sm text-gray-500">No clear savings patterns in your recent spending.</p>
      )}

      {hasCards && (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            {data.recommendations.map((rec) => (
              <RecommendationCard key={rec.key} rec={rec} onAccept={handleAccept} onDismiss={handleDismiss} />
            ))}
            {data.goals.map((goal) => (
              <GoalTrackerCard key={goal.id} goal={goal} onStop={handleStop} />
            ))}
          </div>
          <p className="mt-2 text-[11px] text-gray-400">
            Automated, based on your imported data — not financial advice. Verify before acting.
          </p>
        </>
      )}

      {undo && (
        <button onClick={handleUndo} className="mt-2 text-xs font-medium text-blue-600 hover:text-blue-700">
          Undo dismiss
        </button>
      )}
    </SectionCard>
  );
}
