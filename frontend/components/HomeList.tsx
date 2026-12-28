"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { createHome, getHomes } from "@/lib/api";
import { formatUsd } from "@/lib/chartPalette";
import HomeForm from "@/components/HomeForm";
import type { Home, HomeInput } from "@/lib/types";

export default function HomeList() {
  const [homes, setHomes] = useState<Home[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  const load = () => {
    getHomes()
      .then(setHomes)
      .catch((e) => setError(e.message));
  };

  useEffect(load, []);

  const handleCreate = async (input: HomeInput) => {
    await createHome(input);
    setShowForm(false);
    load();
  };

  if (error) return <div className="text-red-600">{error}</div>;
  if (homes === null) return <div className="text-gray-500">Loading…</div>;

  return (
    <div>
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-gray-900 mb-1">Home</h2>
        <p className="text-gray-500">
          Track whether your house is building wealth — equity vs. everything you&apos;ve paid into it.
        </p>
      </div>

      {homes.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 mb-6">
          {homes.map((h) => (
            <Link
              key={h.id}
              href={`/home/${h.id}`}
              className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm hover:border-blue-300 hover:shadow transition-all"
            >
              <p className="font-semibold text-gray-900">{h.nickname}</p>
              <p className="text-sm text-gray-500 mt-1">
                Purchased {h.purchase_date} for {formatUsd(h.purchase_price)}
              </p>
            </Link>
          ))}
        </div>
      )}

      {showForm ? (
        <div className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
          <h3 className="font-semibold text-gray-900 mb-4">Add a home</h3>
          <HomeForm onSubmit={handleCreate} onCancel={() => setShowForm(false)} submitLabel="Add home" />
        </div>
      ) : (
        <button
          onClick={() => setShowForm(true)}
          className="rounded-xl bg-blue-600 px-4 py-3 text-white font-semibold hover:bg-blue-700 transition-colors"
        >
          {homes.length > 0 ? "Add another home" : "Add a home"}
        </button>
      )}
    </div>
  );
}
