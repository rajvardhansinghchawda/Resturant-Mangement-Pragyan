import { FOOD_TYPE_LABELS, type FoodType } from "@/lib/menu/api";

const COLOURS: Record<FoodType, string> = { VEG: "border-green text-green", NON_VEG: "border-red text-red", EGG: "border-orange text-orange" };

/** The Indian veg / non-veg square-and-dot mark, with a text label for screen readers. */
export function FoodTypeMark({ type }: { type: FoodType }) {
  return (
    <span className={`inline-grid size-4 shrink-0 place-items-center rounded-[3px] border-2 ${COLOURS[type]}`} title={FOOD_TYPE_LABELS[type]}>
      <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
      <span className="sr-only">{FOOD_TYPE_LABELS[type]}</span>
    </span>
  );
}
