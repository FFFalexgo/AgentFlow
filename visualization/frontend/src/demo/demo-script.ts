export const UPLOAD_DURATION = 1000
export const STAGE_DURATION = 4000

export type DemoStage = {
  nodes: string[]
  message: string
  skipped?: string[]
}

export const DEMO_STAGES: DemoStage[] = [
  {
    nodes: ["document_ai_extraction"],
    message:
      "Using Document AI to extract document image information and paystub fields.",
  },
  {
    nodes: [
      "current_base_pay_check",
      "current_gross_pay_check",
      "ytd_gross_pay_check",
    ],
    message:
      "Checking current base pay, current gross pay, and YTD gross pay in parallel.",
  },
  {
    nodes: ["current_total_deductions_decide"],
    message: "Checking whether current-period deductions can be calculated.",
  },
  {
    nodes: ["current_total_deductions_calc"],
    skipped: ["current_total_deductions_skip"],
    message:
      "Checking the sum of current-period deductions. Following the calculation branch.",
  },
  {
    nodes: ["ytd_total_deductions_decide"],
    message: "Checking whether year-to-date deductions can be calculated.",
  },
  {
    nodes: ["ytd_total_deductions_calc"],
    skipped: ["ytd_total_deductions_skip"],
    message:
      "Checking the sum of year-to-date deductions. Following the calculation branch.",
  },
  {
    nodes: ["current_net_pay_check"],
    message: "Checking current net pay against gross pay minus deductions.",
  },
  {
    nodes: ["ytd_net_pay_decide"],
    message: "Checking YTD net pay against YTD gross pay and deductions.",
  },
  {
    nodes: ["expected_fields_check", "numerical_fields_check"],
    message: "Checking expected fields and numerical fields in parallel.",
  },
  {
    nodes: ["ei_value_pattern_check"],
    message: "Checking the EI value pattern to select the applicable branch.",
  },
  {
    nodes: ["ei_check_current_nonzero_b1"],
    skipped: [
      "ei_check_current_and_ytd_zero_b2",
      "ei_check_current_zero_and_ytd_nonzero_b3",
    ],
    message:
      "Checking EI with a current-period deduction present. Bypassing the other EI branches.",
  },
  {
    nodes: ["cpp_value_pattern_check"],
    message: "Checking the CPP value pattern to select the applicable branch.",
  },
  {
    nodes: ["cpp_check_post_2024_combined_b4"],
    skipped: [
      "cpp_check_no_pension_row_b1",
      "cpp_check_pre_2024_b2",
      "cpp_check_post_2024_separate_b3",
      "cpp_check_post_2024_cpp2_not_required_b5",
    ],
    message:
      "Checking combined CPP deductions for a post-2024 paystub. Bypassing the other CPP branches.",
  },
]

export const VISITED_NODES = DEMO_STAGES.flatMap((stage) => stage.nodes)
export type DemoNodeStatus =
  "pending" | "running" | "visited" | "skipped" | "completed"

export function demoNodeStatuses(
  nodeIds: string[],
  stageIndex: number,
  complete: boolean
): Record<string, DemoNodeStatus> {
  const statuses: Record<string, DemoNodeStatus> = Object.fromEntries(
    nodeIds.map((id) => [id, complete ? "skipped" : "pending"])
  )
  DEMO_STAGES.forEach((stage, index) => {
    if (!complete && index > stageIndex) return
    stage.nodes.forEach((id) => {
      statuses[id] = complete
        ? "completed"
        : index === stageIndex
          ? "running"
          : "visited"
    })
    stage.skipped?.forEach((id) => {
      statuses[id] = "skipped"
    })
  })
  return statuses
}
