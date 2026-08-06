import { useEffect, useRef, useState } from "react"
import * as d3 from "d3"

import type { ExecutionSnapshot, GraphDocument } from "@/types"

type GraphCanvasProps = {
  graph: GraphDocument
  execution: ExecutionSnapshot
  selectedNodeId: string | null
  onSelectNode: (nodeId: string) => void
}

type PositionedNode = {
  id: string
  title: string
  titleLines: string[]
  category: string
  x: number
  y: number
  height: number
  status: string
}

type Edge = { source: string; target: string }

const NODE_WIDTH = 190
const NODE_HALF_WIDTH = NODE_WIDTH / 2
const NODE_HORIZONTAL_GAP = 230
const NODE_VERTICAL_GAP = 56
const TITLE_LINE_HEIGHT = 17
const GRAPH_TOP_OFFSET = 76

function graphEdges(graph: GraphDocument): Edge[] {
  const edges = new Map<string, Edge>()
  const addEdge = (source: string, target: string) => {
    edges.set(`${source}\u0000${target}`, { source, target })
  }
  Object.entries(graph.nodes).forEach(([source, node]) => {
    node.next?.forEach((target) => addEdge(source, target))
    Object.values(node.branches ?? {}).forEach((branch) => {
      branch.next.forEach((target) => addEdge(source, target))
    })
  })
  return [...edges.values()]
}

function graphLayers(graph: GraphDocument, edges: Edge[]): string[][] {
  const ids = Object.keys(graph.nodes)
  const incoming = new Map(ids.map((id) => [id, 0]))
  const targets = new Map(ids.map((id) => [id, [] as string[]]))
  const depth = new Map(ids.map((id) => [id, 0]))

  edges.forEach(({ source, target }) => {
    incoming.set(target, (incoming.get(target) ?? 0) + 1)
    targets.get(source)?.push(target)
  })

  const queue = ids.filter((id) => incoming.get(id) === 0)
  const processed = new Set<string>()
  while (queue.length) {
    const id = queue.shift()!
    processed.add(id)
    targets.get(id)?.forEach((target) => {
      depth.set(target, Math.max(depth.get(target) ?? 0, (depth.get(id) ?? 0) + 1))
      incoming.set(target, (incoming.get(target) ?? 1) - 1)
      if (incoming.get(target) === 0) queue.push(target)
    })
  }

  let finalDepth = Math.max(0, ...depth.values())
  ids.filter((id) => !processed.has(id)).forEach((id) => {
    finalDepth += 1
    depth.set(id, finalDepth)
  })

  const layers: string[][] = []
  ids.forEach((id) => {
    const layer = depth.get(id) ?? 0
    if (!layers[layer]) layers[layer] = []
    layers[layer].push(id)
  })
  return layers.filter(Boolean)
}

function wrapTitle(value: string, maxCharacters: number) {
  return value.trim().split(/\s+/).reduce((lines, word) => {
    const current = lines.at(-1)
    if (!current || `${current} ${word}`.length > maxCharacters) {
      lines.push(word)
    } else {
      lines[lines.length - 1] = `${current} ${word}`
    }
    return lines
  }, [] as string[])
}

function nodeHeight(category: string, lineCount: number) {
  const baseHeight = category === "decide" ? 112 : 82
  return baseHeight + Math.max(0, lineCount - 2) * TITLE_LINE_HEIGHT
}

function nodePath(category: string, height: number) {
  if (category === "decide") {
    return `M${NODE_HALF_WIDTH},0 L${NODE_WIDTH},${height / 2} L${NODE_HALF_WIDTH},${height} L0,${height / 2} Z`
  }
  if (category === "observe") {
    return `M12,0 H174 L${NODE_WIDTH},16 V${height - 12} Q${NODE_WIDTH},${height} 178,${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
  }
  return `M12,0 H178 Q${NODE_WIDTH},0 ${NODE_WIDTH},12 V${height - 12} Q${NODE_WIDTH},${height} 178,${height} H12 Q0,${height} 0,${height - 12} V12 Q0,0 12,0 Z`
}

export function GraphCanvas({
  graph,
  execution,
  selectedNodeId,
  onSelectNode,
}: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const transformRef = useRef(d3.zoomIdentity)
  const graphIdRef = useRef("")
  const [size, setSize] = useState({ width: 0, height: 0 })

  useEffect(() => {
    if (!containerRef.current) return
    const observer = new ResizeObserver(([entry]) => {
      setSize({
        width: Math.max(entry.contentRect.width, 320),
        height: Math.max(entry.contentRect.height, 480),
      })
    })
    observer.observe(containerRef.current)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!svgRef.current || !size.width || !size.height) return
    const svg = d3.select(svgRef.current)
    svg.selectAll("*").remove()

    const edges = graphEdges(graph)
    const layers = graphLayers(graph, edges)
    const history = new Map(execution.history.map((entry) => [entry.node_id, entry.status]))
    const centerX = Math.max(size.width / 2, 470)
    const nodeRows = layers.map((layer) =>
      layer.map((id) => {
        const category = graph.nodes[id].category
        const title = graph.nodes[id].title
        const titleLines = wrapTitle(title, category === "decide" ? 17 : 25)
        return {
          id,
          title,
          titleLines,
          category,
          x: 0,
          y: 0,
          height: nodeHeight(category, titleLines.length),
          status:
            execution.current_node_id === id ? "running" : history.get(id) ?? "pending",
        }
      })
    )
    let nextLayerTop = 0
    const nodes: PositionedNode[] = nodeRows.flatMap((layer) => {
      const layerHeight = Math.max(...layer.map((item) => item.height))
      const layerCenterY = nextLayerTop + layerHeight / 2
      nextLayerTop += layerHeight + NODE_VERTICAL_GAP
      return layer.map((item, index) => ({
        ...item,
        x: centerX + (index - (layer.length - 1) / 2) * NODE_HORIZONTAL_GAP,
        y: layerCenterY,
      }))
    })
    const positions = new Map(nodes.map((node) => [node.id, node]))
    const root = svg.append("g")

    const definitions = svg.append("defs")
    definitions
      .append("marker")
      .attr("id", "graph-arrow")
      .attr("viewBox", "0 -5 10 10")
      .attr("refX", 9)
      .attr("markerWidth", 6)
      .attr("markerHeight", 6)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-5L10,0L0,5")

    root
      .append("g")
      .attr("class", "graph-edges")
      .selectAll("path")
      .data(edges)
      .join("path")
      .attr("class", (edge) => {
        const sourceStatus = positions.get(edge.source)?.status
        const targetStatus = positions.get(edge.target)?.status
        if (targetStatus === "running") return "is-active"
        if (sourceStatus === "completed" && targetStatus === "completed") {
          return "is-completed"
        }
        return null
      })
      .attr("d", (edge) => {
        const source = positions.get(edge.source)!
        const target = positions.get(edge.target)!
        const startX = source.x
        const startY = source.y + source.height / 2
        const endX = target.x
        const endY = target.y - target.height / 2
        const middleY = startY + (endY - startY) / 2
        return `M${startX},${startY} C${startX},${middleY} ${endX},${middleY} ${endX},${endY}`
      })
      .attr("marker-end", "url(#graph-arrow)")

    const node = root
      .append("g")
      .attr("class", "graph-nodes")
      .selectAll<SVGGElement, PositionedNode>("g")
      .data(nodes)
      .join("g")
      .attr("class", (item) =>
        [
          "graph-node",
          `is-${item.status}`,
          item.id === selectedNodeId ? "is-selected" : "",
        ].join(" ")
      )
      .attr("data-node-id", (item) => item.id)
      .attr("role", "button")
      .attr("tabindex", 0)
      .attr("aria-label", (item) => `${item.title}, ${item.status}`)
      .attr("transform", (item) =>
        `translate(${item.x - NODE_HALF_WIDTH},${item.y - item.height / 2})`
      )
      .on("click", (_, item) => onSelectNode(item.id))
      .on("keydown", (event: KeyboardEvent, item) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault()
          onSelectNode(item.id)
        }
      })

    node
      .append("path")
      .attr("class", (item) => `graph-node-shape is-${item.category}`)
      .attr("d", (item) => nodePath(item.category, item.height))
    node
      .append("circle")
      .attr("class", "graph-node-signal")
      .attr("cx", (item) => (item.category === "decide" ? 68 : 18))
      .attr("cy", (item) => (item.category === "decide" ? 30 : 19))
      .attr("r", 3)
    node
      .append("text")
      .attr("class", "graph-node-category")
      .attr("x", (item) => (item.category === "decide" ? 78 : 28))
      .attr("y", (item) => (item.category === "decide" ? 33 : 22))
      .text((item) => item.category)
    node
      .append("text")
      .attr("class", "graph-node-title")
      .attr("x", (item) => (item.category === "decide" ? NODE_HALF_WIDTH : 16))
      .attr("text-anchor", (item) => (item.category === "decide" ? "middle" : "start"))
      .each(function (item) {
        const titleCenterY = item.height * (item.category === "decide" ? 0.62 : 0.64)
        const firstLineY =
          titleCenterY - ((item.titleLines.length - 1) * TITLE_LINE_HEIGHT) / 2
        d3.select(this)
          .selectAll("tspan")
          .data(item.titleLines)
          .join("tspan")
          .attr("x", item.category === "decide" ? NODE_HALF_WIDTH : 16)
          .attr("y", (_, index) => firstLineY + index * TITLE_LINE_HEIGHT)
          .text((line) => line)
      })
    node.append("title").text((item) => `${item.title}\n${item.id}`)

    const zoom = d3
      .zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.35, 2.2])
      .on("zoom", (event) => {
        transformRef.current = event.transform
        root.attr("transform", event.transform.toString())
      })
    svg.call(zoom)

    const graphKey = `${graph.graph_metadata.graph_id}:${graph.graph_metadata.graph_version}`
    if (graphIdRef.current !== graphKey) {
      graphIdRef.current = graphKey
      const bounds = root.node()?.getBBox()
      if (bounds) {
        const scale = Math.min(1, (size.width * 0.72) / bounds.width)
        const x = size.width / 2 - scale * (bounds.x + bounds.width / 2)
        const y = GRAPH_TOP_OFFSET - scale * bounds.y
        svg.call(zoom.transform, d3.zoomIdentity.translate(x, y).scale(scale))
      }
    } else {
      svg.call(zoom.transform, transformRef.current)
    }

    return () => {
      svg.on(".zoom", null)
    }
  }, [execution, graph, onSelectNode, selectedNodeId, size])

  return (
    <div ref={containerRef} className="graph-canvas" aria-label="Policy execution graph">
      <svg ref={svgRef} width="100%" height="100%" />
    </div>
  )
}
