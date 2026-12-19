import { Suspense } from "react";
import { Loading } from "@/components/ui/States";
import { AlertQueue } from "./AlertQueue";

export default function Page() {
  return (
    <Suspense fallback={<Loading label="Loading the queue" />}>
      <AlertQueue />
    </Suspense>
  );
}
