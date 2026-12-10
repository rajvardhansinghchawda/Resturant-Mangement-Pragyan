"use client";

import { useState } from "react";
import { SelectField } from "@/components/ui/SelectField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import type { Outlet } from "@/lib/settings/api";

/**
 * The outlet a screen works on: the user's outlets from the API, the last choice
 * remembered on this device. One outlet: no choice to make.
 */
export function useOutletChoice(storageKey: string) {
  const outlets = useApiData<Page<Outlet>>("/outlets/?page_size=100");
  const [chosen, setChosen] = useState(() =>
    typeof window === "undefined" ? "" : (window.localStorage.getItem(storageKey) ?? ""),
  );
  const list = outlets.data?.results ?? [];
  const outlet = list.find((o) => o.public_id === chosen) ?? list[0];
  const choose = (id: string) => {
    setChosen(id);
    try {
      window.localStorage.setItem(storageKey, id);
    } catch {
      // not remembered; fine
    }
  };
  return { outlets, list, outlet, choose };
}

export function OutletPicker({ list, outlet, choose }: { list: Outlet[]; outlet: Outlet; choose: (id: string) => void }) {
  if (list.length < 2) return <p className="self-end pb-2 font-medium">{outlet.name}</p>;
  return (
    <SelectField
      label="Outlet"
      value={outlet.public_id}
      onChange={(e) => choose(e.target.value)}
      options={list.map((o) => ({ value: o.public_id, label: o.name }))}
    />
  );
}
