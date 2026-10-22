The standalone Paystub demo

Open `visualization/frontend/dist-demo/paystub-demo.html` directly in Chrome. This single file embeds the Paystub demo graph, its policy documents, application code, styles, and fonts. It works without a server or internet connection. It contains no runtime dependency on the Python source, graph API, WebSocket, or AgentFlow executor.

For a localhost preview, run this from the worktree root using the project Python environment:

```powershell
python -m http.server 8767 --bind 127.0.0.1 --directory visualization/frontend/dist-demo
```

Open `http://127.0.0.1:8767/`. This command serves static files only. Port 8767 must be free; do not run the Python visualization server on the same port.

Click Upload paystub to show a simulated one-second upload, then click Run Agentflow. No file picker opens and no document is read or sent. The sample document thumbnail is illustrative. The run has 13 four-second stages (52 seconds total), including the two parallel groups. Pause holds the current stage; Resume gives that stage a new four seconds. Reset returns to the upload step, and Run again repeats the traversal after completion.

The route starts with Document AI extraction, checks current base pay, current gross pay, and YTD gross pay in parallel, follows both deduction calculation branches, checks current and YTD net pay, checks expected and numerical fields in parallel, then takes the current-period EI deduction branch and the post-2024 combined CPP branch. Finished nodes dim during the run. At completion, all 16 visited nodes and their connecting edges light up; the eight unused nodes stay dim. The log describes the check at each stage without claiming a real validation result.

The right pane defaults to two-thirds of the desktop workspace. Its upper area has a 2:1 split: the policy document on the left and an empty rounded paystub-detail placeholder on the right. The policy owns its scroll area and highlight markers. The lower rounded dialog contains the sample thumbnail, traversal log, and controls. On narrow screens the pane stacks below the graph. Selecting a graph node inspects its policy; the next timed stage restores the active stage's policy. Reduced-motion preferences disable camera and policy scroll animation.

Rebuild after changing the demo graph, policies, script, or UI:

```powershell
cd visualization/frontend
npm run build:demo
npm run test:demo
```

The build produces the static `dist-demo` folder and the self-contained `dist-demo/paystub-demo.html`. Only the Paystub demo is bundled. The build uses frontend source files, but the resulting deck does not access source files at runtime. The separate regular visualization remains available with its existing build and Python server commands.
