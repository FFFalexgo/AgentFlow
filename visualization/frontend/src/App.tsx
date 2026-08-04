import { useEffect, useState } from "react"
import { LoaderCircleIcon } from "lucide-react"
import { toast } from "sonner"

import { AppSidebar, type Page } from "@/components/app-sidebar"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { Toaster } from "@/components/ui/sonner"
import { GraphPage } from "@/pages/graph-page"
import { PolicyPage } from "@/pages/policy-page"
import { api } from "@/lib/api"
import type { Bootstrap } from "@/types"

export function App() {
  const [page, setPage] = useState<Page>("graph")
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null)
  const [packagePath, setPackagePath] = useState("")

  useEffect(() => {
    api.bootstrap()
      .then((data) => {
        setBootstrap(data)
        setPackagePath(data.packages[0]?.path ?? "")
      })
      .catch((error: Error) => toast.error(error.message))
  }, [])

  return (
    <SidebarProvider defaultOpen={false}>
      <AppSidebar page={page} onNavigate={setPage} />
      <SidebarInset className="min-w-0 overflow-hidden">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border/60 px-4">
          <SidebarTrigger />
          <div className="h-4 w-px bg-border" />
          <div className="min-w-0">
            <p className="text-sm font-medium capitalize">{page}</p>
            <p className="truncate text-xs text-muted-foreground">
              {packagePath || "No graph package discovered"}
            </p>
          </div>
        </header>
        {!bootstrap ? (
          <div className="flex flex-1 items-center justify-center text-muted-foreground">
            <LoaderCircleIcon className="animate-spin" />
            <span className="ml-2 text-sm">Loading workspace</span>
          </div>
        ) : page === "graph" ? (
          <GraphPage
            bootstrap={bootstrap}
            packagePath={packagePath}
            onPackageChange={setPackagePath}
          />
        ) : (
          <PolicyPage packagePath={packagePath} />
        )}
      </SidebarInset>
      <Toaster position="bottom-right" richColors />
    </SidebarProvider>
  )
}

export default App
