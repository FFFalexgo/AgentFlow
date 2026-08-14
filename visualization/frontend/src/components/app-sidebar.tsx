import {
  FileTextIcon,
  NetworkIcon,
  OrbitIcon,
  PanelLeftIcon,
  SettingsIcon,
} from "lucide-react"

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"

export type Page = "policy" | "graph" | "settings"

type AppSidebarProps = React.ComponentProps<typeof Sidebar> & {
  page: Page
  onNavigate: (page: Page) => void
}

const pages = [
  { id: "policy" as const, label: "Policy", icon: FileTextIcon },
  { id: "graph" as const, label: "Graph", icon: NetworkIcon },
  { id: "settings" as const, label: "Settings", icon: SettingsIcon },
]

export function AppSidebar({ page, onNavigate, ...props }: AppSidebarProps) {
  const { isMobile, setOpen, setOpenMobile, state, toggleSidebar } =
    useSidebar()
  const toggleLabel =
    state === "collapsed" ? "Expand sidebar" : "Collapse sidebar"

  function expandSidebar() {
    if (isMobile) {
      setOpenMobile(true)
    } else if (state === "collapsed") {
      setOpen(true)
    }
  }

  return (
    <Sidebar collapsible="icon" variant="inset" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              size="lg"
              tooltip="AgentFlow"
              onClick={expandSidebar}
              aria-label="Expand AgentFlow sidebar"
            >
              <span className="flex aspect-square size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                <OrbitIcon />
              </span>
              <span className="grid min-w-0 flex-1 text-left leading-tight">
                <span className="truncate font-semibold">AgentFlow</span>
                <span className="truncate text-xs text-muted-foreground">
                  BMO Digital Core AI
                </span>
              </span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Workspace</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {pages.map((item) => (
                <SidebarMenuItem key={item.id}>
                  <SidebarMenuButton
                    isActive={page === item.id}
                    onClick={() => onNavigate(item.id)}
                    tooltip={item.label}
                  >
                    <item.icon />
                    <span>{item.label}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              onClick={toggleSidebar}
              tooltip={toggleLabel}
              aria-label={toggleLabel}
            >
              <PanelLeftIcon />
              <span>{toggleLabel}</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
    </Sidebar>
  )
}
