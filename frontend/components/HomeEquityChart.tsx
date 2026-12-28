"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { HomeCashSpentBreakdown, HomeEquityPoint } from "@/lib/types";
import {
  CHART_AQUA,
  CHART_AXIS,
  CHART_BLUE,
  CHART_BLUE_DARK,
  CHART_BLUE_LIGHT,
  CHART_GRID,
  CHART_INK_MUTED,
  CHART_INK_SECONDARY,
  CHART_RED,
  formatUsd,
} from "@/lib/chartPalette";

const CHART_HEIGHT = 220;

function ChartCard({
  title,
  tooltip,
  children,
  height,
}: {
  title: string;
  tooltip?: string;
  children: React.ReactNode;
  height: number;
}) {
  return (
    <div className="rounded-xl border border-gray-200 bg-white p-3 h-full">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-400 mb-2">
        {title}
        {tooltip && (
          <span title={tooltip} className="ml-1 normal-case cursor-help text-gray-400">
            ⓘ
          </span>
        )}
      </p>
      <ResponsiveContainer width="100%" height={height}>
        {children as never}
      </ResponsiveContainer>
    </div>
  );
}

function dateLabel(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", year: "2-digit" });
}

const BREAKDOWN_ROWS: { key: keyof HomeCashSpentBreakdown; label: string; fill: string }[] = [
  { key: "interest_paid", label: "Interest paid", fill: CHART_RED },
  { key: "escrow_paid", label: "Taxes / insurance", fill: CHART_BLUE },
  { key: "down_payment", label: "Down payment", fill: CHART_BLUE_DARK },
  { key: "closing_costs", label: "Closing costs", fill: CHART_BLUE_LIGHT },
];

function CashSpentBreakdownBarChart({ breakdown }: { breakdown: HomeCashSpentBreakdown }) {
  const data = BREAKDOWN_ROWS.map((row) => ({ label: row.label, amount: breakdown[row.key], fill: row.fill }));

  return (
    <ChartCard title="Cash spent breakdown" height={CHART_HEIGHT}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 20, left: 4, bottom: 0 }}>
        <CartesianGrid horizontal={false} stroke={CHART_GRID} />
        <XAxis type="number" tickFormatter={(v) => formatUsd(Number(v))} hide />
        <YAxis
          type="category"
          dataKey="label"
          width={100}
          tickLine={false}
          axisLine={false}
          tick={{ fill: CHART_INK_SECONDARY, fontSize: 11 }}
        />
        <Tooltip
          cursor={{ fill: "rgba(11,11,11,0.04)" }}
          formatter={(v) => formatUsd(Number(v))}
          contentStyle={{ borderRadius: 8, border: `1px solid ${CHART_GRID}`, fontSize: 12 }}
        />
        <Bar dataKey="amount" radius={[0, 4, 4, 0]} maxBarSize={20}>
          {data.map((row) => (
            <Cell key={row.label} fill={row.fill} />
          ))}
        </Bar>
      </BarChart>
    </ChartCard>
  );
}

export default function HomeEquityChart({
  points,
  cashSpentBreakdown,
}: {
  points: HomeEquityPoint[];
  cashSpentBreakdown?: HomeCashSpentBreakdown;
}) {
  if (points.length === 0) {
    return (
      <div className="rounded-xl border border-gray-200 bg-gray-50 p-8 text-center text-sm text-gray-500">
        Upload mortgage statements to see how equity builds over time.
      </div>
    );
  }

  const data = points.map((p) => ({ ...p, label: dateLabel(p.date) }));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[2fr_1fr] gap-3">
      <ChartCard
        title="Equity vs. cash spent over time"
        tooltip="Cash spent = down payment + closing costs + all interest and escrow/taxes/insurance paid to date. Principal paid isn't counted — it reduces your loan balance directly, which already shows up as equity."
        height={CHART_HEIGHT}
      >
        <LineChart data={data} margin={{ top: 4, right: 12, left: 4, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke={CHART_GRID} />
          <XAxis
            dataKey="label"
            tickLine={false}
            axisLine={{ stroke: CHART_AXIS }}
            tick={{ fill: CHART_INK_MUTED, fontSize: 11 }}
          />
          <YAxis
            tickFormatter={(v) => formatUsd(Number(v))}
            tickLine={false}
            axisLine={false}
            tick={{ fill: CHART_INK_MUTED, fontSize: 11 }}
            width={72}
          />
          <Tooltip
            formatter={(v) => formatUsd(Number(v))}
            contentStyle={{ borderRadius: 8, border: `1px solid ${CHART_GRID}`, fontSize: 12 }}
          />
          <Legend wrapperStyle={{ fontSize: 11, color: CHART_INK_SECONDARY }} iconType="circle" iconSize={8} />
          <Line type="monotone" dataKey="equity" name="Equity" stroke={CHART_AQUA} strokeWidth={2} dot={false} />
          <Line
            type="monotone"
            dataKey="cumulative_cash_spent"
            name="Cash spent"
            stroke={CHART_RED}
            strokeWidth={2}
            dot={false}
          />
        </LineChart>
      </ChartCard>
      {cashSpentBreakdown && <CashSpentBreakdownBarChart breakdown={cashSpentBreakdown} />}
    </div>
  );
}
