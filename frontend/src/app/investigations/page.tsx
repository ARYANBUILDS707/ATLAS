import { redirect } from "next/navigation";

/** The former workspace address: now Research mode. */
export default async function Investigations({ searchParams }: { searchParams: Promise<Record<string, string>> }) {
  const query = new URLSearchParams(await searchParams).toString();
  redirect(`/research${query ? `?${query}` : ""}`);
}
