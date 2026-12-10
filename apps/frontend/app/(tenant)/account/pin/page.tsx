import { PinForm } from "@/components/session/PinForm";

/** Any member may set a PIN; it only matters for people who can approve (ADR 0009). */
export default function PinPage() {
  return <PinForm />;
}
