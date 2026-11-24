import type { Metadata } from "next";
import "./globals.css";
import "./branding.css";
import { ConfirmationProvider } from "../components/ConfirmationProvider";

export const metadata: Metadata = {
  title: "iCommand360 | Security Enterprise OS",
  description: "Secure executive visibility across security workforce, client sites, contracts, incidents and finance.",
  robots: { index: false, follow: false },
};
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><ConfirmationProvider>{children}</ConfirmationProvider></body></html>;
}
