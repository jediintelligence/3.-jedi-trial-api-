// Relay from the Render app to Betfair, run in Sydney. Read calls only.
// Auth: x-relay-secret must match the RELAY_SECRET secret. Nothing is logged or stored.
const REST = "/exchange/betting/rest/v1.0/";
const LOGIN = "https://identitysso.betfair.com.au/api/login";
const API = "https://api.betfair.com";
// Anything not listed is refused, so no bet can be placed through here.
const ROUTES: Record<string, [string, string[]]> = {
  "/api/login": [LOGIN, ["POST"]],
  [REST + "listEventTypes/"]: [API + REST + "listEventTypes/", ["GET", "POST"]],
  [REST + "listMarketCatalogue/"]: [API + REST + "listMarketCatalogue/", ["POST"]],
  [REST + "listMarketBook/"]: [API + REST + "listMarketBook/", ["POST"]],
};

const refuse = (status: number, why: string) => Response.json({ relay_error: why }, { status });

async function digest(text: string) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}

async function same(a: string, b: string) {
  const [x, y] = [await digest(a), await digest(b)];
  return x.reduce((diff, byte, i) => diff | (byte ^ y[i]), 0) === 0;
}

Deno.serve(async (req: Request) => {
  const secret = Deno.env.get("RELAY_SECRET") ?? "";
  if (secret.length < 32) {
    // Names and whether empty, never values.
    const seen = Object.entries(Deno.env.toObject())
      .filter(([name]) => name.toUpperCase().includes("RELAY"))
      .map(([name, value]) => [JSON.stringify(name), value ? "shorter than 32" : "empty"]);
    return Response.json({ relay_error: "RELAY_SECRET not set or shorter than 32",
                           seen: Object.fromEntries(seen) }, { status: 503 });
  }
  if (!(await same(req.headers.get("x-relay-secret") ?? "", secret))) return refuse(401, "bad secret");
  const path = new URL(req.url).pathname.split("/betfair-relay")[1] ?? "";
  const route = ROUTES[path];
  if (!route || !route[1].includes(req.method)) return refuse(404, "route not allowed");

  const headers = new Headers({
    "Accept": "application/json",
    "User-Agent": "BetTruth/0.1 (+https://jedi-trial-api.onrender.com)",
  });
  for (const name of ["X-Application", "X-Authentication", "Content-Type"]) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }
  try {
    const upstream = await fetch(route[0], {
      method: req.method,
      headers,
      body: req.method === "POST" ? await req.arrayBuffer() : undefined,
      redirect: "manual",
      signal: AbortSignal.timeout(25000),
    });
    return new Response(await upstream.arrayBuffer(), {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "application/octet-stream",
        "x-relay-upstream": "1",
      },
    });
  } catch (e) {
    return refuse(502, "upstream " + (e as Error).name);
  }
});
