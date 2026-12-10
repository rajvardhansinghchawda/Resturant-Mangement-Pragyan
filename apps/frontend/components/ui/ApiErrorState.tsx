import type { ApiError } from "@/lib/api/errors";
import { Card } from "./Card";
import { Forbidden } from "./Forbidden";

/**
 * What a page shows when loading its data failed. 403s get the access explanation;
 * everything else gets the API's own message plus the request id for support.
 * (401 never reaches here: the SessionProvider has already gone to /login.)
 */
export function ApiErrorState({ error }: { error: ApiError }) {
  if (error.status === 403 && error.code === "outlet_forbidden") {
    return <Forbidden reason="outlet" requestId={error.requestId} />;
  }
  if (error.status === 403) return <Forbidden requestId={error.requestId} />;
  return (
    <Card>
      <div className="px-6 py-12 text-center" role="alert">
        <h2 className="text-base font-semibold">Something went wrong</h2>
        <p className="mt-1 text-muted">{error.message}</p>
        {error.requestId && <p className="mt-3 text-xs text-muted">Reference: {error.requestId}</p>}
      </div>
    </Card>
  );
}
