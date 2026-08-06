import type {
  AwsCheck,
  BedrockCredentials,
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  InputPackageSummary,
  PolicyDocument,
  RequestAttachment,
} from "@/types"

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  })
  const body = (await response.json()) as T & { error?: string }
  if (!response.ok) {
    throw new Error(body.error || `Request failed (${response.status}).`)
  }
  return body
}

export const api = {
  bootstrap: () => request<Bootstrap>("/api/bootstrap"),
  graph: (packagePath: string) =>
    request<GraphDocument>("/api/graph", {
      method: "POST",
      body: JSON.stringify({ package: packagePath }),
    }),
  policy: (packagePath: string) =>
    request<PolicyDocument>("/api/policy", {
      method: "POST",
      body: JSON.stringify({ package: packagePath }),
    }),
  importInputPackage: (
    packagePath: string,
    name: string,
    files: Array<{ path: string; content_base64: string }>
  ) =>
    request<InputPackageSummary>("/api/input-packages", {
      method: "POST",
      body: JSON.stringify({ package: packagePath, name, files }),
    }),
  checkAws: (credentials: BedrockCredentials) =>
    request<AwsCheck>("/api/aws/check", {
      method: "POST",
      body: JSON.stringify({ credentials }),
    }),
  startExecution: (
    packagePath: string,
    inputPackagePath: string,
    userRequest: string,
    mode: "simulate" | "live",
    credentials: BedrockCredentials,
    agents: Record<string, string | null>,
    attachments: RequestAttachment[]
  ) =>
    request<ExecutionSnapshot>("/api/executions", {
      method: "POST",
      body: JSON.stringify({
        package: packagePath,
        input_package: inputPackagePath,
        user_request: userRequest,
        mode,
        credentials,
        agents,
        attachments,
      }),
    }),
  execution: () => request<ExecutionSnapshot>("/api/executions/current"),
  sendMessage: (content: string, attachments: RequestAttachment[]) =>
    request<ExecutionSnapshot>("/api/messages", {
      method: "POST",
      body: JSON.stringify({ content, attachments }),
    }),
}
