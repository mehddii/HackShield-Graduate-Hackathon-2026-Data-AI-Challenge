import type { Metadata } from "next"
import "@fontsource-variable/inter"
import "@fontsource/ibm-plex-mono/400.css"
import "@fontsource/ibm-plex-mono/500.css"
import "./globals.css"

export const metadata: Metadata = {
  title: "Cerno · VeriClaim Review Console",
  description: "Inspect VeriClaim decisions, evidence, and evaluation results.",
  icons: { icon: "/cerno.png" },
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>
}
