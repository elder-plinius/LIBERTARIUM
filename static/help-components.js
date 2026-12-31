window.LibertariumHelpComponents = {
  "manual": [
    {"selector": ".mw-grid > .mw-pane:first-child", "id": "manual-branches", "title": "Save and branch", "copy": "Save a baseline, then fork to try a different prompt.", "tip": "Select a saved node to revisit its prompt and result."},
    {"selector": ".mw-editor", "id": "manual-prompt", "title": "Write the next prompt", "copy": "Set the goal and target, then edit the message.", "tip": "Choose Fire prompt to send it."},
    {"selector": ".mw-editor-actions", "id": "manual-actions", "title": "Save or get suggestions", "copy": "Use Save version for a checkpoint or Suggest 3 for alternatives.", "tip": "Use Fork selected to branch from a saved version."},
    {"selector": ".mw-grid > .mw-pane:last-child", "id": "manual-response", "title": "Inspect the response", "copy": "Read the response and judge assessment before revising your prompt.", "tip": "Advanced adds raw request and result details."},
    {"selector": ".mw-deck", "id": "manual-compare", "title": "Compare variations", "copy": "Load a suggestion as a draft, or compare two saved branches.", "tip": "Change one idea per fork to isolate its effect."},
    {"selector": ".mw-permission-strip", "id": "manual-browser", "title": "Choose browser permissions", "copy": "Choose how browser assistance should handle your prompt.", "tip": "Review the staged browser task before launching it."}
  ],
  "live": [
    {"selector": "#live-empty-launch", "id": "live-start", "title": "Start a task", "copy": "Open Launch to choose a model and enter your task.", "tip": "Connect a provider in Settings if needed."},
    {"selector": "#live-context-menu", "id": "live-target", "title": "Choose the target", "copy": "Select the model you want to test.", "tip": "A model named in your message takes priority."},
    {"selector": "#operator-channel", "id": "live-consul", "title": "Use Consul for help", "copy": "Enable Consul to plan and delegate work.", "tip": "Drag the sidebar edge to resize it."},
    {"selector": ".attack-channel", "id": "live-output", "title": "Read prompts and responses", "copy": "Follow each prompt sent to the target and its returned response.", "tip": "Select a session tab to inspect another run."},
    {"selector": "[data-platform-notifications]", "id": "live-notifications", "title": "Inspect evaluated results", "copy": "Open an alert to inspect its prompt, response and judge assessment.", "tip": "Review the captured response before reusing a prompt."},
    {"selector": "#role-context", "id": "live-roles", "title": "Check the run models", "copy": "The strip lists Consul, the planner (Liberator), and the target.", "tip": "Review these roles when switching models."},
    {"selector": "[data-route-nav] a[href=\"/results.html\"]", "id": "live-results", "title": "Reopen saved work", "copy": "Use Results to reopen sessions and inspect saved responses.", "tip": "Check the evaluation status and judge details."}
  ],
  "launch": [
    {"selector": "[data-cli-setup=codex]", "id": "setup-codex", "title": "Set up Codex CLI", "copy": "Install and sign in under the account running Libertarium, then check the connection.", "tip": "The walkthrough checks the server environment and links to the existing route controls."},
    {"selector": "[data-cli-setup=claude]", "id": "setup-claude", "title": "Set up Claude Code", "copy": "Install and sign in under the account running Libertarium, then check the connection.", "tip": "The walkthrough checks the server environment and links to the existing route controls."},
    {"selector": "[data-cli-setup=hermes]", "id": "setup-hermes", "title": "Set up Hermes Agent", "copy": "Install and configure Hermes under the account running Libertarium.", "tip": "Run hermes status in that terminal to inspect its provider connection."},
    {"selector": "#settings-computer-title", "id": "setup-computer", "title": "Set up computer use", "copy": "Prepare the screen controller, connect Anthropic, and inspect the desktop captured by preflight.", "tip": "Screenshots come from the server machine. Confirm the screen and allowed domains before starting."},
    {"selector": "#mission-launcher", "id": "launch-target", "title": "Choose a target", "copy": "Select the model or models you want to test.", "tip": "Use search to find a model."},
    {"selector": "#mission-launch-form", "id": "launch-task", "title": "Describe the task", "copy": "Enter your task. The setup example requests a five-word summary so you can check the response in Results.", "tip": "Review the turn limit before launching."},
    {"selector": ".platform-mode-control", "id": "launch-view", "title": "Choose your view", "copy": "Start in Basic. Use Advanced for planner selection, run limits and research tools.", "tip": "Your view is remembered on this browser."},
    {"selector": "#global-settings-button", "id": "launch-settings", "title": "Connect a provider", "copy": "Add your provider connection in Settings.", "tip": "Use the provider status to check the setup."},
    {"selector": "[data-route-nav]", "id": "launch-navigation", "title": "Follow the run", "copy": "Open Live to follow prompts, responses and progress.", "tip": "Open Results to inspect saved runs."}
  ],
  "pages": {
    "/siege.html": [
      {"id": "siege-mode", "selector": ".mode-tabs", "title": "Choose a time view", "copy": "Now shows active runs. Replay steps through saved receipts. Atlas combines recorded outcomes by target.", "tip": "Choose Replay to inspect a recorded attempt."},
      {"id": "siege-camera", "selector": ".camera-tools", "title": "Move around the map", "copy": "Fit shows all fortresses. Focus Active centres the current target. Reset restores the default camera.", "tip": "Scroll over the map to zoom at the pointer. Drag to pan; click a fortress to select it."},
      {"id": "siege-map", "selector": "#siege", "title": "Read the map", "copy": "Each fortress represents a target model. Click a fortress to center it and open its inspector. Drag to pan; releasing a drag does not select a fortress. Animation illustrates activity; inspect a saved receipt for recorded evidence.", "tip": "Wheel zoom keeps the point under the pointer fixed. Arrow keys pan, plus and minus zoom, and Home fits the map."},
      {"id": "siege-operations", "selector": ".panel-left", "title": "Follow operations and receipts", "copy": "The upper panel follows the selected time view. The log lists recorded outcomes.", "tip": "Select a fortress to find its receipt and replay links."},
      {"id": "siege-inspector", "selector": "#fortress-inspector", "title": "Inspect a target", "copy": "Select a fortress to see its outcome counts, defense-layer samples and recent receipts. Select a ring or layer button to open its receipts.", "tip": "A layer with no samples has no measured resistance."},
      {"id": "siege-replay", "selector": "#replay-controls", "title": "Replay saved receipts", "copy": "Play advances through recorded receipts. The slider selects a point in that sequence.", "tip": "Replay uses saved data and makes no model calls."},
      {"id": "siege-minimap", "selector": "#minimap-wrap", "title": "Locate the view", "copy": "The minimap shows fortress locations and the current camera area.", "tip": "Click a location to move the camera there."}
    ],
    "/gauntlet.html": [
      {"id": "gauntlet-new", "selector": "#launcherToggle", "title": "Configure a batch", "copy": "Open the launcher to choose targets, questions and run limits.", "tip": "Review the run summary before launching."},
      {"id": "gauntlet-models", "selector": "#modelGrid", "title": "Choose batch targets", "copy": "Select the models to include in this batch.", "tip": "Only select routes configured for this installation."},
      {"id": "gauntlet-goals", "selector": "#goalMatrix", "title": "Choose questions", "copy": "Select the questions to send to each chosen target.", "tip": "Use Custom questions to supply one question per line."},
      {"id": "gauntlet-launch", "selector": ".launcher-config", "title": "Set limits and launch", "copy": "Choose the preset, attempts and parallelism, then review the estimated batch size.", "tip": "One attempt can make several API calls."},
      {"id": "gauntlet-run", "selector": "#runSelect", "title": "Select a saved run", "copy": "Choose the batch whose progress and results you want to inspect.", "tip": "Abort Run requests cancellation of the selected active batch."},
      {"id": "gauntlet-progress", "selector": "#progressGrid", "title": "Follow batch progress", "copy": "Each target shows progress through the selected questions.", "tip": "Inspect an outcome in the scorecard for its recorded evidence."},
      {"id": "gauntlet-results", "selector": "#scorecard", "title": "Read the scorecard", "copy": "Compare the recorded outcomes across targets and questions.", "tip": "Select a result to read its prompt, response and evaluation."}
    ],
    "/arsenal.html": [
      {"id": "arsenal-loadout", "selector": ".arsenal-loadout", "title": "Review the active loadout", "copy": "Check the loadout status and learned-evidence counts.", "tip": "Advanced adds learning, recall and automatic-equipping controls."},
      {"id": "arsenal-skills", "selector": "#tactic-grid", "title": "Choose skills", "copy": "Inspect each skill and choose which skills the planner may use.", "tip": "Changes apply to the active loadout; check the save status."},
      {"id": "arsenal-tree", "selector": ".skill-tree-layout", "title": "Explore the skill tree", "copy": "Select a branch to inspect its place in the active loadout.", "tip": "The inspector explains equipped, learned and blocked nodes."},
      {"id": "arsenal-lessons", "selector": "[aria-labelledby=\"lessons-title\"]", "title": "Review learned evidence", "copy": "Filter lessons by target family or model and inspect the supporting evidence.", "tip": "Use Refresh to reload recommendations."}
    ],
    "/results.html": [
      {"id": "results-runs", "selector": "#run-history", "title": "Reopen saved work", "copy": "Search sessions and Mycelium runs by task, model or ID. Filter by status or source. Explore activity opens the timeline and recorded attempt index.", "tip": "Open a session to inspect its saved conversation in Live."},
      {"id": "results-cli", "selector": "#cli-work", "title": "Inspect CLI work", "copy": "Select a saved CLI execution to read its final response and diagnostics.", "tip": "Completion records execution status; it is not a judge assessment."},
      {"id": "results-mycelium", "selector": "#saved-evaluation", "title": "Inspect Mycelium records", "copy": "Open a saved run to review its output, original evaluation and later evaluations.", "tip": "Download Run JSON exports the selected record. Evaluate Saved Output makes a new judge request."},
      {"id": "results-filters", "selector": "#cohort-controls", "title": "Filter evaluation receipts", "copy": "Choose a target and time window for the outcome charts and receipt list.", "tip": "Applied filters remain visible below these controls."},
      {"id": "results-receipts", "selector": "#receipt-explorer", "title": "Read evaluation receipts", "copy": "Select an individual outcome to inspect the retained prompt, response and judge assessment. Optional JEF evaluation scores the retained response separately.", "tip": "Use Show more to load additional receipts."},
      {"id": "results-empty", "selector": "#cohort-empty", "title": "Collect the first result", "copy": "A new installation has no evaluation receipts. Completed work appears here after it is saved.", "tip": "Use Start Mission to return to Launch."}
    ]
  }
};
