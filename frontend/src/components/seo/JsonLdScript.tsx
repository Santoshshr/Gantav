import { safeJsonLdStringify } from "@/lib/seo";

interface JsonLdScriptProps {
  data: Record<string, unknown>;
}

/**
 * Server-compatible JSON-LD renderer. Always serializes through `safeJsonLdStringify`
 * to prevent `</script>` injection from backend text fields.
 */
export function JsonLdScript({ data }: JsonLdScriptProps) {
  const serialized = safeJsonLdStringify(data);
  return <script type="application/ld+json">{serialized}</script>;
}

