export const runtime = "nodejs"

const responseHeaders = { "Cache-Control": "no-store" }

export async function POST(request: Request) {
  const contentType = request.headers.get("content-type")
  if (!request.body || !contentType?.startsWith("multipart/form-data;")) {
    return Response.json({ error: "invalid_input", detail: "Upload a multipart claim bundle." },
      { status: 422, headers: responseHeaders })
  }

  try {
    const baseUrl = process.env.VERICLAIM_API_URL || "http://127.0.0.1:8000"
    const options: RequestInit & { duplex: "half" } = {
      method: "POST",
      headers: { "Content-Type": contentType },
      body: request.body,
      duplex: "half",
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(180_000)]),
    }
    const upstream = await fetch(`${baseUrl.replace(/\/+$/, "")}/claims`, options)
    return new Response(upstream.body, {
      status: upstream.status,
      headers: { ...responseHeaders, "Content-Type": upstream.headers.get("content-type") ?? "application/json" },
    })
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError"
    return Response.json({
      error: timedOut ? "stage_timeout" : "backend_unavailable",
      detail: timedOut ? "VeriClaim exceeded the request deadline." : "Could not reach the VeriClaim API.",
    }, { status: timedOut ? 504 : 502, headers: responseHeaders })
  }
}
