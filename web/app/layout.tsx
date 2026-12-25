import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import Frame from "@/components/Frame";

export const metadata: Metadata = {
  title: "Gehirn WMS · Warehouse decisions, live",
  description: "A warehouse management system that decides when to pick, how to pick, where to store and who does what, and plans again when anything changes.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet" />
        <meta name="theme-color" content="#0c0d0f" />
      </head>
      <body>
        <AuthProvider>
          <Frame>{children}</Frame>
        </AuthProvider>
      </body>
    </html>
  );
}
