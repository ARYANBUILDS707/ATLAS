import { MapCanvas } from "@/components/map-canvas";
import { SystemStatusBar } from "@/components/system-status";

export default function Home() {
  return (
    <>
      <section aria-label="System status" className="px-6 py-3">
        <SystemStatusBar />
      </section>
      <MapCanvas />
    </>
  );
}
