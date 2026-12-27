"use client";

import { useState } from "react";
import { AppShell } from "@/components/app-shell";
import { AuthGuard } from "@/components/auth-guard";
import { GenieChat } from "@/components/genie-chat";

export default function HomePage() {
  const [cartOpen, setCartOpen] = useState(false);

  return (
    <AuthGuard>
      <AppShell fullHeight cartOpen={cartOpen} onCartOpenChange={setCartOpen}>
        <GenieChat onOpenCart={() => setCartOpen(true)} />
      </AppShell>
    </AuthGuard>
  );
}
