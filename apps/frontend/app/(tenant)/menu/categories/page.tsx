import { CategoriesEditor } from "@/components/menu/CategoriesEditor";
import { MenuPage } from "@/components/menu/MenuPage";

export default function MenuCategoriesPage() {
  return (
    <MenuPage anyOf={["menu.edit"]}>
      <CategoriesEditor />
    </MenuPage>
  );
}
