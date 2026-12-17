import type { Metadata } from "next";
import "@fontsource-variable/plus-jakarta-sans";
import "maplibre-gl/dist/maplibre-gl.css";
import "./styles.css";
import "./workspace.css";

export const metadata: Metadata = {
  title: { default: "ChargeLink", template: "%s | ChargeLink" },
  description: "ChargeLink driver, operator, and admin workspaces.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
