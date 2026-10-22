import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import "../index.css"
import "./demo.css"
import { PaystubDemo } from "./paystub-demo"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PaystubDemo />
  </StrictMode>
)
