import { MenuImport } from "@/components/menu/MenuImport";
import { MenuPage } from "@/components/menu/MenuPage";

export default function MenuImportPage() {
  return (
    <MenuPage anyOf={["menu.edit"]}>
      <MenuImport />
    </MenuPage>
  );
}
