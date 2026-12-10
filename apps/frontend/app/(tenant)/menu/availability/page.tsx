import { AvailabilityGrid } from "@/components/menu/AvailabilityGrid";
import { MenuPage } from "@/components/menu/MenuPage";

export default function MenuAvailabilityPage() {
  return (
    <MenuPage anyOf={["menu.availability"]}>
      <AvailabilityGrid />
    </MenuPage>
  );
}
