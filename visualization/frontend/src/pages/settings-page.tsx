import { useState } from "react"
import {
  CheckCircle2Icon,
  CloudIcon,
  KeyRoundIcon,
  LoaderCircleIcon,
  RadioIcon,
  RouteIcon,
  SaveIcon,
  SquareTerminalIcon,
} from "lucide-react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { Input } from "@/components/ui/input"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"
import type {
  BedrockCredentials,
  Bootstrap,
  ModelProvider,
  ProviderAgentSettings,
  ProviderConnection,
  ProviderSettings,
} from "@/types"

const providers = [
  {
    id: "aws" as const,
    name: "AWS Bedrock",
    description: "Managed foundation models in your AWS account and region.",
    icon: CloudIcon,
  },
  {
    id: "openrouter" as const,
    name: "OpenRouter",
    description: "One API key with model routing across supported providers.",
    icon: RouteIcon,
  },
  {
    id: "codex" as const,
    name: "Codex app-server",
    description: "Local, subscription-backed inference through Codex.",
    icon: SquareTerminalIcon,
  },
]

const emptyCredentials: BedrockCredentials = {
  access_key_id: "",
  secret_access_key: "",
  session_token: "",
}

const credentialFieldByVariable: Record<string, keyof BedrockCredentials> = {
  AWS_ACCESS_KEY_ID: "access_key_id",
  AWS_SECRET_ACCESS_KEY: "secret_access_key",
  AWS_SESSION_TOKEN: "session_token",
}

type SettingsPageProps = {
  bootstrap: Bootstrap
  settings: ProviderSettings
  onChange: (settings: ProviderSettings) => void
}

function providerDetails(provider: ModelProvider) {
  return providers.find((candidate) => candidate.id === provider)!
}

function connectionLabel(status: ProviderConnection["status"]) {
  return {
    not_tested: "Not connected",
    checking: "Connecting",
    ready: "Connected",
    failed: "Connection failed",
  }[status]
}

function formatAwsCredentialBlock(credentials: BedrockCredentials) {
  if (!Object.values(credentials).some(Boolean)) return ""
  const quote = (value: string) => JSON.stringify(value)
  return [
    `export AWS_ACCESS_KEY_ID=${quote(credentials.access_key_id)}`,
    `export AWS_SECRET_ACCESS_KEY=${quote(credentials.secret_access_key)}`,
    `export AWS_SESSION_TOKEN=${quote(credentials.session_token)}`,
  ].join("\n")
}

function parseAwsCredentialBlock(block: string) {
  const credentials = { ...emptyCredentials }
  for (const sourceLine of block.split(/\r?\n/)) {
    const line = sourceLine.trim()
    if (!line) continue
    const match = line.match(
      /^(?:export\s+)?(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*=\s*(.*)$/
    )
    if (!match) {
      throw new Error('Use one export AWS_NAME="value" assignment per line.')
    }
    const field = credentialFieldByVariable[match[1]]
    let value = match[2].trim()
    const quote = value[0]
    if (quote === '"' || quote === "'") {
      if (!value.endsWith(quote)) {
        throw new Error(`${match[1]} has an unmatched quote.`)
      }
      value = value.slice(1, -1)
    }
    credentials[field] = value
  }
  return credentials
}

export function SettingsPage({
  bootstrap,
  settings,
  onChange,
}: SettingsPageProps) {
  const [draftProvider, setDraftProvider] = useState(settings.provider)
  const [draftAgents, setDraftAgents] = useState(settings.agents)
  const [credentialBlock, setCredentialBlock] = useState(
    formatAwsCredentialBlock(settings.awsCredentials)
  )
  const [openrouterApiKey, setOpenrouterApiKey] = useState(
    settings.openrouterApiKey
  )
  const [formError, setFormError] = useState<string | null>(null)

  const activeProvider = providerDetails(settings.provider)
  const viewedProvider = providerDetails(draftProvider)
  const connection = settings.connections[draftProvider]
  const connecting = Object.values(settings.connections).some(
    (providerConnection) => providerConnection.status === "checking"
  )
  const modelOptions = [...connection.models]

  Object.values(draftAgents[draftProvider]).forEach((agent) => {
    if (
      connection.status === "ready" &&
      agent.model &&
      !modelOptions.some((model) => model.id === agent.model)
    ) {
      modelOptions.unshift({
        id: agent.model,
        name: agent.model,
        provider: "Configured",
        streaming: false,
        reasoning_efforts: agent.reasoning ? [agent.reasoning] : [],
      })
    }
  })

  function updateConnection(provider: ModelProvider, next: ProviderConnection) {
    onChange({
      ...settings,
      connections: { ...settings.connections, [provider]: next },
    })
  }

  function invalidateConnection(provider: ModelProvider) {
    updateConnection(provider, {
      status: "not_tested",
      models: [],
      error: null,
    })
  }

  function updateAgent(role: string, values: Partial<ProviderAgentSettings>) {
    setDraftAgents((current) => ({
      ...current,
      [draftProvider]: {
        ...current[draftProvider],
        [role]: { ...current[draftProvider][role], ...values },
      },
    }))
    setFormError(null)
  }

  function selectModel(role: string, modelId: string) {
    const model = modelOptions.find((option) => option.id === modelId)
    const currentReasoning = draftAgents[draftProvider][role].reasoning
    const reasoning = model?.reasoning_efforts.includes(currentReasoning ?? "")
      ? currentReasoning
      : (model?.reasoning_efforts[0] ?? null)
    updateAgent(role, { model: modelId, reasoning })
  }

  async function connectProvider() {
    setFormError(null)
    let credentials: Record<string, string> = {}
    try {
      if (draftProvider === "aws")
        credentials = parseAwsCredentialBlock(credentialBlock)
      if (draftProvider === "openrouter")
        credentials = { api_key: openrouterApiKey }
    } catch (error) {
      const message = (error as Error).message
      setFormError(message)
      toast.error(message)
      return
    }

    updateConnection(draftProvider, {
      status: "checking",
      models: [],
      error: null,
    })
    try {
      const result = await api.checkProvider(draftProvider, credentials)
      const next: ProviderConnection = {
        status: result.status === "ready" ? "ready" : "failed",
        models: result.models,
        error: result.error,
      }
      updateConnection(draftProvider, next)
      if (next.status === "ready") {
        toast.success(
          `${viewedProvider.name} connected. ${next.models.length} models available.`
        )
      } else {
        toast.error(result.error || `${viewedProvider.name} connection failed.`)
      }
    } catch (error) {
      const message = (error as Error).message
      updateConnection(draftProvider, {
        status: "failed",
        models: [],
        error: message,
      })
      toast.error(message)
    }
  }

  function saveConfiguration() {
    if (connection.status !== "ready") {
      setFormError("Connect this provider before saving its configuration.")
      return
    }
    const missingRole = Object.entries(draftAgents[draftProvider]).find(
      ([, agent]) => !agent.model.trim()
    )
    if (missingRole) {
      setFormError(`Choose a model for the ${missingRole[0]} agent.`)
      return
    }

    let awsCredentials = settings.awsCredentials
    try {
      if (draftProvider === "aws")
        awsCredentials = parseAwsCredentialBlock(credentialBlock)
    } catch (error) {
      setFormError((error as Error).message)
      return
    }

    onChange({
      ...settings,
      provider: draftProvider,
      agents: draftAgents,
      awsCredentials,
      openrouterApiKey,
    })
    setFormError(null)
    toast.success(`${viewedProvider.name} saved as the active provider.`)
  }

  function reasoningOptions(modelId: string) {
    return (
      modelOptions.find((model) => model.id === modelId)?.reasoning_efforts ??
      []
    )
  }

  return (
    <main className="settings-workspace">
      <header className="settings-heading">
        <div>
          <h1>Settings</h1>
          <p>
            Connect a provider, choose agent models, then save it for live graph
            executions.
          </p>
        </div>
        <Badge variant="default">
          <CheckCircle2Icon data-icon="inline-start" />
          Active: {activeProvider.name}
        </Badge>
      </header>

      <div className="settings-layout">
        <nav className="provider-nav" aria-label="Model providers">
          {providers.map((provider) => (
            <button
              key={provider.id}
              type="button"
              className={cn(
                "provider-option",
                draftProvider === provider.id && "is-active"
              )}
              disabled={connecting}
              onClick={() => {
                setDraftProvider(provider.id)
                setFormError(null)
              }}
              aria-pressed={draftProvider === provider.id}
            >
              <provider.icon aria-hidden="true" />
              <span>
                <span className="provider-option-title">
                  <strong>{provider.name}</strong>
                  {settings.provider === provider.id && <small>Active</small>}
                </span>
                <small>{provider.description}</small>
              </span>
            </button>
          ))}
        </nav>

        <Card className="settings-panel">
          <CardHeader>
            <div className="settings-provider-title">
              <span className="settings-provider-icon">
                <viewedProvider.icon />
              </span>
              <div>
                <CardTitle>{viewedProvider.name}</CardTitle>
                <p>{viewedProvider.description}</p>
              </div>
              <Badge
                variant={connection.status === "ready" ? "default" : "outline"}
              >
                {connectionLabel(connection.status)}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="settings-form">
            {draftProvider === "aws" && (
              <section className="settings-section">
                <div>
                  <h2>Credentials</h2>
                  <p>
                    {bootstrap.aws.region
                      ? `Runtime region: ${bootstrap.aws.region}`
                      : "The runtime has no configured AWS region."}
                  </p>
                </div>
                <Field>
                  <FieldLabel htmlFor="aws-credentials">
                    AWS environment exports
                  </FieldLabel>
                  <Textarea
                    id="aws-credentials"
                    rows={4}
                    wrap="off"
                    autoComplete="off"
                    spellCheck={false}
                    disabled={connection.status === "checking"}
                    className="min-h-28 font-mono text-xs"
                    value={credentialBlock}
                    onChange={(event) => {
                      setCredentialBlock(event.target.value)
                      invalidateConnection("aws")
                      setFormError(null)
                    }}
                    placeholder={
                      'export AWS_ACCESS_KEY_ID="..."\nexport AWS_SECRET_ACCESS_KEY="..."\nexport AWS_SESSION_TOKEN="..."'
                    }
                  />
                  <FieldDescription>
                    Leave empty to use the default boto3 credential chain.
                  </FieldDescription>
                </Field>
              </section>
            )}

            {draftProvider === "openrouter" && (
              <section className="settings-section">
                <div>
                  <h2>Authentication</h2>
                  <p>
                    The key is used to fetch the model catalog and run the
                    selected models.
                  </p>
                </div>
                <Field>
                  <FieldLabel htmlFor="openrouter-api-key">API key</FieldLabel>
                  <Input
                    id="openrouter-api-key"
                    type="password"
                    autoComplete="new-password"
                    disabled={connection.status === "checking"}
                    value={openrouterApiKey}
                    onChange={(event) => {
                      setOpenrouterApiKey(event.target.value)
                      invalidateConnection("openrouter")
                      setFormError(null)
                    }}
                    placeholder="Uses OPENROUTER_API_KEY when empty"
                  />
                </Field>
              </section>
            )}

            {draftProvider === "codex" && (
              <section className="settings-section codex-auth-note">
                <KeyRoundIcon aria-hidden="true" />
                <div>
                  <h2>Local authentication</h2>
                  <p>
                    Codex app-server uses the account authenticated on this
                    machine. Run <code>python -m executor codex-login</code> if
                    connection fails.
                  </p>
                </div>
              </section>
            )}

            <section className="settings-connect-step">
              <div>
                <h2>Connect and fetch models</h2>
                <p>
                  Verify access before choosing the models used by each agent
                  role.
                </p>
              </div>
              <Button
                onClick={connectProvider}
                disabled={connection.status === "checking"}
              >
                {connection.status === "checking" ? (
                  <LoaderCircleIcon
                    className="animate-spin"
                    data-icon="inline-start"
                  />
                ) : (
                  <RadioIcon data-icon="inline-start" />
                )}
                {connection.status === "ready"
                  ? "Reconnect and refresh"
                  : "Connect and fetch"}
              </Button>
            </section>

            {connection.error && (
              <p className="settings-error" role="alert">
                {connection.error}
              </p>
            )}

            <section
              className={cn(
                "settings-section",
                connection.status !== "ready" && "is-disabled"
              )}
            >
              <div>
                <h2>Agent models</h2>
                <p>
                  {connection.status === "ready"
                    ? `${modelOptions.length} models available. Choose one for each role.`
                    : "Connect first to unlock available models and reasoning levels."}
                </p>
              </div>
              <FieldGroup className="settings-fields">
                {Object.entries(draftAgents[draftProvider]).map(
                  ([role, agent]) => {
                    const efforts = reasoningOptions(agent.model)
                    return (
                      <div
                        className={cn(
                          "agent-settings-row",
                          efforts.length === 0 && "single-column"
                        )}
                        key={role}
                      >
                        <Field>
                          <FieldLabel htmlFor={`settings-${role}-model`}>
                            {role} model
                          </FieldLabel>
                          <Select
                            value={
                              connection.status === "ready" ? agent.model : ""
                            }
                            onValueChange={(model) => {
                              if (model) selectModel(role, model)
                            }}
                            disabled={
                              connection.status !== "ready" ||
                              modelOptions.length === 0
                            }
                          >
                            <SelectTrigger
                              id={`settings-${role}-model`}
                              className="w-full"
                            >
                              <SelectValue placeholder="Connect to load models" />
                            </SelectTrigger>
                            <SelectContent>
                              {modelOptions.map((model) => (
                                <SelectItem key={model.id} value={model.id}>
                                  {model.provider} · {model.name}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </Field>
                        {efforts.length > 0 && (
                          <Field>
                            <FieldLabel htmlFor={`settings-${role}-reasoning`}>
                              Reasoning
                            </FieldLabel>
                            <Select
                              value={agent.reasoning ?? efforts[0]}
                              onValueChange={(reasoning) => {
                                if (reasoning) updateAgent(role, { reasoning })
                              }}
                              disabled={connection.status !== "ready"}
                            >
                              <SelectTrigger
                                id={`settings-${role}-reasoning`}
                                className="w-full"
                              >
                                <SelectValue />
                              </SelectTrigger>
                              <SelectContent>
                                {efforts.map((effort) => (
                                  <SelectItem key={effort} value={effort}>
                                    {effort}
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                          </Field>
                        )}
                      </div>
                    )
                  }
                )}
              </FieldGroup>
            </section>

            {formError && (
              <p className="settings-error" role="alert">
                {formError}
              </p>
            )}

            <div className="settings-actions">
              <Button
                onClick={saveConfiguration}
                disabled={connection.status !== "ready"}
              >
                <SaveIcon data-icon="inline-start" />
                Save as active provider
              </Button>
              <p>
                {settings.provider === draftProvider
                  ? `${viewedProvider.name} is currently active.`
                  : `Saving will switch live runs from ${activeProvider.name} to ${viewedProvider.name}.`}
              </p>
            </div>
          </CardContent>
        </Card>
      </div>
    </main>
  )
}
