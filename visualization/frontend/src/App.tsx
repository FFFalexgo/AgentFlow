import { useEffect, useState } from "react"
import { LoaderCircleIcon } from "lucide-react"
import { toast } from "sonner"

import { AppSidebar, type Page } from "@/components/app-sidebar"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { Toaster } from "@/components/ui/sonner"
import { GraphPage } from "@/pages/graph-page"
import { PolicyPage } from "@/pages/policy-page"
import { SettingsPage } from "@/pages/settings-page"
import { api } from "@/lib/api"
import type { Bootstrap, ProviderSettings } from "@/types"

export function App() {
  const [page, setPage] = useState<Page>("graph")
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null)
  const [packagePath, setPackagePath] = useState("")
  const [providerSettings, setProviderSettings] =
    useState<ProviderSettings | null>(null)

  useEffect(() => {
    api
      .bootstrap()
      .then((data) => {
        setBootstrap(data)
        setPackagePath(data.packages[0]?.path ?? "")
        setProviderSettings({
          provider: data.provider,
          agents: data.providerAgents,
          awsCredentials: {
            access_key_id: "",
            secret_access_key: "",
            session_token: "",
          },
          openrouterApiKey: "",
          connections: {
            aws: { status: "not_tested", models: [], error: null },
            openrouter: { status: "not_tested", models: [], error: null },
            codex: { status: "not_tested", models: [], error: null },
          },
        })
      })
      .catch((error: Error) => toast.error(error.message))
  }, [])

  return (
    <SidebarProvider defaultOpen={false}>
      <AppSidebar page={page} onNavigate={setPage} />
      <SidebarInset className="min-w-0 overflow-hidden">
        {!bootstrap || !providerSettings ? (
          <div className="flex flex-1 items-center justify-center text-muted-foreground">
            <LoaderCircleIcon className="animate-spin" />
            <span className="ml-2 text-sm">Loading workspace</span>
          </div>
        ) : page === "graph" ? (
          <GraphPage
            bootstrap={bootstrap}
            packagePath={packagePath}
            onPackageChange={setPackagePath}
            providerSettings={providerSettings}
          />
        ) : page === "policy" ? (
          <PolicyPage packagePath={packagePath} />
        ) : (
          <SettingsPage
            bootstrap={bootstrap}
            settings={providerSettings}
            onChange={setProviderSettings}
          />
        )}
      </SidebarInset>
      <Toaster position="bottom-right" richColors />
    </SidebarProvider>
  )
}

export default App
