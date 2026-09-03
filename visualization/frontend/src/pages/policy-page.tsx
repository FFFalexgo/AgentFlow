import { useEffect, useState } from "react"
import { FileQuestionIcon, FileTextIcon, LoaderCircleIcon } from "lucide-react"
import { toast } from "sonner"

import { PolicyPreview } from "@/components/policy-preview"
import { Badge } from "@/components/ui/badge"
import { api } from "@/lib/api"
import type { PolicyDocument } from "@/types"

export function PolicyPage({ packagePath }: { packagePath: string }) {
  const [result, setResult] = useState<{
    packagePath: string
    policy: PolicyDocument | null
    error: string | null
  }>({ packagePath: "", policy: null, error: null })

  useEffect(() => {
    if (!packagePath) return
    api
      .policy(packagePath)
      .then((policy) => setResult({ packagePath, policy, error: null }))
      .catch((requestError: Error) => {
        setResult({
          packagePath,
          policy: null,
          error: requestError.message,
        })
        toast.error(requestError.message)
      })
  }, [packagePath])

  if (!packagePath) {
    return (
      <div className="policy-empty-state">
        <FileQuestionIcon aria-hidden="true" />
        <h1>No policy found</h1>
        <p>
          Add a valid graph package to the graph folder, then reload the
          workspace.
        </p>
      </div>
    )
  }

  if (result.packagePath === packagePath && result.error) {
    return (
      <div className="policy-empty-state">
        <FileQuestionIcon aria-hidden="true" />
        <h1>Policy unavailable</h1>
        <p>{result.error}</p>
      </div>
    )
  }

  if (result.packagePath !== packagePath || !result.policy) {
    return (
      <div className="flex flex-1 items-center justify-center text-muted-foreground">
        <LoaderCircleIcon className="animate-spin" />
        <span className="ml-2 text-sm">Loading policy</span>
      </div>
    )
  }

  const policy = result.policy

  return (
    <div className="policy-workspace">
      <div className="policy-editor">
        <header className="policy-editor-bar">
          <div className="policy-editor-tab">
            <FileTextIcon />
            <div className="min-w-0">
              <h1 className="truncate text-sm font-medium">{policy.title}</h1>
              <p className="truncate text-xs text-muted-foreground">
                {policy.source}
              </p>
            </div>
          </div>
          <Badge variant="outline">Markdown preview</Badge>
        </header>
        <PolicyPreview policy={policy} />
      </div>
    </div>
  )
}
