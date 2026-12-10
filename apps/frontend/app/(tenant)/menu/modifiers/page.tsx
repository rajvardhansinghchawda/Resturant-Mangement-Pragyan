import { ModifierGroupsEditor } from "@/components/menu/ModifierGroupsEditor";
import { MenuPage } from "@/components/menu/MenuPage";

export default function MenuModifiersPage() {
  return (
    <MenuPage anyOf={["menu.edit"]}>
      <ModifierGroupsEditor />
    </MenuPage>
  );
}
