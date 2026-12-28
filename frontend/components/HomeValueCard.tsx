"use client";

import { useState } from "react";
import { addHomeValueEstimate, fetchAutomatedHomeValue } from "@/lib/api";
import { formatUsd } from "@/lib/chartPalette";

export default function HomeValueCard({
  homeId,
  currentValue,
  hasEstimate,
  onUpdated,
}: {
  homeId: number;
  currentValue: number;
  hasEstimate: boolean;
  onUpdated: () => void;
}) {
  const [manualValue, setManualValue] = useState("");
  const [manualDate, setManualDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [address, setAddress] = useState("");
  const [savingManual, setSavingManual] = useState(false);
  const [fetchingAuto, setFetchingAuto] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [autoUnavailable, setAutoUnavailable] = useState(false);

  const handleManualSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualValue) return;
    setSavingManual(true);
    setError(null);
    try {
      await addHomeValueEstimate(homeId, manualDate, Number(manualValue));
      setManualValue("");
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save this value.");
    } finally {
      setSavingManual(false);
    }
  };

  const handleAutoFetch = async () => {
    if (!address.trim()) {
      setError("Enter the property address to look up an automated estimate.");
      return;
    }
    setFetchingAuto(true);
    setError(null);
    setAutoUnavailable(false);
    try {
      await fetchAutomatedHomeValue(homeId, address.trim());
      onUpdated();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Couldn't fetch an automated estimate.";
      setError(message);
      setAutoUnavailable(true);
    } finally {
      setFetchingAuto(false);
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <p className="text-xs font-medium text-gray-500">Current estimated value</p>
        <p className="text-2xl font-bold text-gray-900 tabular-nums">{formatUsd(currentValue)}</p>
        {!hasEstimate && (
          <p className="text-xs text-gray-400 mt-1">
            No value entered yet — showing purchase price. Add a current estimate below.
          </p>
        )}
      </div>

      <form onSubmit={handleManualSave} className="space-y-2">
        <p className="text-xs font-medium text-gray-500">Add a manual value</p>
        <div className="flex gap-2">
          <input
            type="number"
            min={0}
            step="0.01"
            placeholder="Current value"
            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            value={manualValue}
            onChange={(e) => setManualValue(e.target.value)}
          />
          <input
            type="date"
            className="rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            value={manualDate}
            onChange={(e) => setManualDate(e.target.value)}
          />
          <button
            type="submit"
            disabled={savingManual || !manualValue}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 transition-colors disabled:opacity-40"
          >
            {savingManual ? "Saving…" : "Save"}
          </button>
        </div>
      </form>

      <div className="space-y-2 border-t border-gray-100 pt-4">
        <p className="text-xs font-medium text-gray-500">Or get an automated estimate</p>
        <div className="flex gap-2">
          <input
            type="text"
            placeholder="Property address"
            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />
          <button
            type="button"
            onClick={handleAutoFetch}
            disabled={fetchingAuto}
            className="rounded-lg bg-gray-100 hover:bg-gray-200 px-4 py-2 text-sm text-gray-700 transition-colors disabled:opacity-40 whitespace-nowrap"
          >
            {fetchingAuto ? "Looking up…" : "Get estimate"}
          </button>
        </div>
        {autoUnavailable && (
          <p className="text-xs text-gray-400">
            Automated estimates aren&apos;t set up for this app yet — use the manual entry above for now.
          </p>
        )}
      </div>

      {error && !autoUnavailable && (
        <p className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-3">{error}</p>
      )}
    </div>
  );
}
