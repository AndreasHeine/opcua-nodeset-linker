<script lang="ts">
  import { escapeText, interpolate, translate, type Locale } from "./i18n/index";
  import type { AppResult } from "./protocol";
  import {
    addRoot,
    commitPolicy,
    DEFAULT_POLICY,
    importCompareFile,
    importFiles,
    removeFile,
    reset as resetSession,
    run,
    searchRootCandidates,
    selectRoot,
    session,
  } from "./state/session";
  import {
    canRun,
    gate,
    isFresh,
    STEPS,
    type StepId,
  } from "./state/workspace";
  import StatusLine from "./components/StatusLine.svelte";
  import Findings from "./components/Findings.svelte";

  let locale = $state<Locale>("en");
  let openStep = $state<StepId>(1);
  let draftConfig = $state(DEFAULT_POLICY);
  let explainQuery = $state("JobStateEnum");
  let waiveRules = $state("");
  let findingPage = $state(1);
  let rootSearchTimer: ReturnType<typeof setTimeout> | null = null;

  const t = (key: string, params?: Record<string, string | number>): string =>
    translate(locale, key, params);

  function failureReason(result: AppResult): string {
    const message = result.summary.message;
    return typeof message === "string" ? message : "";
  }

  /** The reason the current step cannot run, or empty when nothing blocks it. */
  const gateText = $derived.by(() => {
    if ($session.running !== null) return t("gate.running");
    const step = STEPS.find((entry) => entry.id === openStep);
    if (step === undefined) return "";
    if (gate($session.workspace, step.id) !== "ok") return t(`gate.step.${step.id}`);
    if ($session.workspace.stale.includes(step.operation)) return t("gate.stale");
    return "";
  });

  function onFiles(event: Event): void {
    const input = event.target as HTMLInputElement;
    importFiles([...(input.files ?? [])]);
    input.value = "";
  }

  function onCompareSide(event: Event, side: "old" | "new"): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file === undefined) return;
    importCompareFile(file, side);
    input.value = "";
  }

  function onRootSearch(event: Event): void {
    const input = event.target as HTMLInputElement;
    const query = input.value;
    if (rootSearchTimer !== null) clearTimeout(rootSearchTimer);
    rootSearchTimer = setTimeout(() => searchRootCandidates(query), 300);
  }

  function chooseRoot(nodeId: string): void {
    selectRoot(nodeId);
    draftConfig = $session.workspace.configText;
    run("roots");
  }

  function appendRoot(nodeId: string): void {
    addRoot(nodeId);
    draftConfig = $session.workspace.configText;
    run("roots");
  }

  function reset(): void {
    if (rootSearchTimer !== null) clearTimeout(rootSearchTimer);
    rootSearchTimer = null;
    resetSession();
    draftConfig = $session.workspace.configText;
    openStep = 1;
  }
</script>

<div class="shell">
  <header>
    <div>
      <h1>{t("app.title")}</h1>
      <p class="subtitle">{t("app.subtitle")}</p>
    </div>
    <div>
      <label>
        {t("app.language")}
        <select bind:value={locale}>
          <option value="en">English</option>
          <option value="de">Deutsch</option>
        </select>
      </label>
      <button onclick={reset}>{t("app.reset")}</button>
    </div>
  </header>

  <ol class="step-list" id="wizard">
    {#each STEPS as step (step.id)}
      {@const workspace = $session.workspace}
      {@const result = workspace.results[step.operation]}
      {@const blocked = gate(workspace, step.id) !== "ok"}
      {@const fresh = isFresh(workspace, step.operation)}
      <li>
        <details
          class="step"
          id={`step-${step.id}`}
          open={openStep === step.id}
          ontoggle={(event) => {
            const details = event.currentTarget as HTMLDetailsElement;
            if (details.open) openStep = step.id;
          }}
        >
          <summary>
            <span>{step.id}. {t(`step.${step.id}.title`)}</span>
            {#if step.optional}<span class="badge" data-state="optional">{t("step.optional")}</span>{/if}
            {#if fresh}
              <span class="badge" data-state="done">{t("step.done")}</span>
            {:else if result?.status === "FAILED" && !workspace.stale.includes(step.operation)}
              <span class="badge" data-state="failed">{t("step.failed")}</span>
            {:else if result !== undefined && workspace.stale.includes(step.operation)}
              <span class="badge" data-state="stale">{t("step.stale")}</span>
            {:else if blocked && !step.optional}
              <span class="badge" data-state="blocked">{t("step.blocked")}</span>
            {:else if !step.optional}
              <span class="badge" data-state="ready">{t("step.notRun")}</span>
            {/if}
          </summary>
          <div class="step-body">
            {#if gateText !== ""}<p class="gate" role="status">{escapeText(gateText)}</p>{/if}

            {#if step.id === 1}
              <div class="drop-zone">
                <label>
                  {t("files.import")}
                  <input type="file" multiple accept=".xml" onchange={onFiles} />
                </label>
                <p class="subtitle">{t("files.replace")}</p>
                {#if workspace.documents.length === 0}
                  <p>{t("files.none")}</p>
                {:else}
                  <ul class="document-list">
                    {#each workspace.documents as document (document.name)}
                      <li>
                        <span>{escapeText(document.name)} · {document.bytes.byteLength} B</span>
                        <button onclick={() => removeFile(document.name)}>{t("files.remove")}</button>
                      </li>
                    {/each}
                  </ul>
                {/if}
                {#if result !== undefined}
                  <StatusLine status={result.status} locale={locale} />
                  {#if result.status === "FAILED"}
                    <p class="subtitle">{escapeText(result.findings[0]?.message ?? "")}</p>
                  {:else}
                    <p>{escapeText(String(result.summary.nodes ?? 0))} {t("analysis.original")}</p>
                  {/if}
                {/if}
              </div>
            {:else if step.id === 2}
              <p class="subtitle">{t("roots.searchHint")}</p>
              <label>
                {t("roots.search")}
                <input
                  type="search"
                  value={$session.rootSearchQuery}
                  oninput={onRootSearch}
                  disabled={workspace.documents.length === 0}
                  autocomplete="off"
                  spellcheck="false"
                />
              </label>
              {#if $session.rootSearchQuery.length > 0 && $session.rootSearchQuery.length < 2}
                <p class="subtitle">{t("roots.searchMinimum")}</p>
              {/if}
              {#if $session.rootSearchError !== null}
                <p class="config-error" role="status">{escapeText($session.rootSearchError)}</p>
              {:else if $session.rootSearchQuery.length >= 2 && $session.running === null}
                {#if $session.rootCandidates.length === 0}
                  <p class="subtitle">{t("roots.noSearchMatches")}</p>
                {:else}
                  <p>{t("roots.searchMatches", { count: $session.rootCandidates.length })}</p>
                  <ul class="root-candidates" aria-label={t("roots.searchMatchesLabel")}>
                    {#each $session.rootCandidates.slice(0, 100) as candidate (candidate.node_id)}
                      {@const selectedRoots = (workspace.results.roots?.summary.roots as string[] | undefined) ?? []}
                      {@const alreadySelected = selectedRoots.includes(candidate.node_id)}
                      <li>
                        <div>
                          <strong>{escapeText(candidate.browse_name)}</strong>
                          <span class="subtitle">{escapeText(candidate.node_class)}</span>
                          {#if candidate.is_namespace_metadata}
                            <span class="root-warning">{t("roots.namespaceMetadata")}</span>
                          {/if}
                          <code>{escapeText(candidate.node_id)}</code>
                        </div>
                        <div class="root-actions">
                          <button
                            onclick={() => chooseRoot(candidate.node_id)}
                            disabled={candidate.is_namespace_metadata}
                          >
                            {t("roots.replaceRoots")}
                          </button>
                          <button
                            onclick={() => appendRoot(candidate.node_id)}
                            disabled={alreadySelected || candidate.is_namespace_metadata}
                          >
                            {alreadySelected
                              ? t("roots.alreadySelected")
                              : candidate.is_namespace_metadata
                                ? t("roots.notSelectable")
                                : t("roots.addRoot")}
                          </button>
                        </div>
                      </li>
                    {/each}
                  </ul>
                  {#if $session.rootCandidates.length > 100}
                    <p class="subtitle">{t("roots.showLimit", { count: 100 })}</p>
                  {/if}
                {/if}
              {/if}
              {#if result !== undefined}
                {#if result.status === "FAILED"}
                  <StatusLine status={result.status} locale={locale} />
                  {@const reason = failureReason(result)}
                  {#if reason !== ""}
                    <p class="operation-error" role="alert">{escapeText(reason)}</p>
                  {/if}
                  {#if result.findings.length > 0}
                    <Findings findings={result.findings} bind:page={findingPage} locale={locale} />
                  {/if}
                {:else}
                  <p>{t("roots.selectedCount", { count: Number(result.summary.root_count ?? 0) })}</p>
                  <pre>{escapeText(((result.summary.roots as string[] | undefined) ?? []).join("\n"))}</pre>
                {/if}
              {/if}
            {:else if step.id === 3}
              <label>
                {t("policy.mode")}
                <textarea
                  rows="8"
                  bind:value={draftConfig}
                  onchange={() => {
                    // Commit only on a real edit: blur after a run must not re-invalidate the
                    // result the run just produced.
                    commitPolicy(draftConfig);
                  }}
                ></textarea>
              </label>
              {#if workspace.configError !== null}
                <p class="operation-error" role="alert">{escapeText(workspace.configError)}</p>
              {:else if result?.status === "FAILED"}
                <StatusLine status={result.status} locale={locale} />
                {@const reason = failureReason(result)}
                {#if reason !== ""}
                  <p class="operation-error" role="alert">{escapeText(reason)}</p>
                {/if}
                {#if result.findings.length > 0}
                  <Findings findings={result.findings} bind:page={findingPage} locale={locale} />
                {/if}
                {#if result.next_actions.length > 0}
                  <div class="recovery">
                    <strong>{t("result.nextActions")}</strong>
                    <ul>
                      {#each result.next_actions as action}
                        <li>{t(`action.${action}`)}</li>
                      {/each}
                    </ul>
                  </div>
                {/if}
              {/if}
            {:else if step.id === 4}
              {@const analysis = workspace.results.reduce}
              {#if analysis !== undefined}
                <StatusLine status={analysis.status} locale={locale} />
                <dl class="counts">
                  {#each Object.entries(analysis.summary) as [key, value]}
                    {#if typeof value === "number"}
                      <div><dt>{t(`analysis.${key}`)}</dt><dd>{value}</dd></div>
                    {/if}
                  {/each}
                </dl>
                <Findings findings={result?.findings ?? analysis.findings} bind:page={findingPage} locale={locale} />
              {/if}
            {:else if step.id === 5}
              <div>
                <label>{t("explain.query")}<input type="text" bind:value={explainQuery} /></label>
                <button
                  onclick={() => run("explain", { query: explainQuery })}
                  aria-disabled={!canRun(workspace, "explain") || $session.running !== null}
                  disabled={!canRun(workspace, "explain") || $session.running !== null}
                >
                  {t("explain.ask")}
                </button>
              </div>
              {#if result !== undefined}
                <StatusLine status={result.status} locale={locale} />
                <pre>{escapeText(String(result.summary.text ?? ""))}</pre>
                <p>{t("explain.hops", { count: ((result.summary.hops as string[]) ?? []).length })}</p>
              {/if}
            {:else if step.id === 6}
              <label>
                {t("diff.old")}
                <input type="file" accept=".xml" onchange={(event) => onCompareSide(event, "old")} />
              </label>
              <label>
                {t("diff.new")}
                <input type="file" accept=".xml" onchange={(event) => onCompareSide(event, "new")} />
              </label>
              <label>{t("diff.waive")}<input type="text" bind:value={waiveRules} /></label>
              <p class="subtitle">{t("diff.notWaivable")}</p>
              {#if result !== undefined}
                <StatusLine status={result.status} locale={locale} />
                <p>{t("diff.gate", { status: String(result.summary.gate ?? result.status) })}</p>
                {#if result.summary.validated === false}
                  <p class="subtitle" role="note">{t("diff.unvalidated")}</p>
                {/if}
                <Findings findings={result.findings} bind:page={findingPage} locale={locale} />
              {/if}
            {:else}
              <button
                onclick={() => run(step.operation, {}, waiveRules.split(/\s+/).filter(Boolean))}
                aria-disabled={!canRun(workspace, step.operation) || $session.running !== null}
                disabled={!canRun(workspace, step.operation) || $session.running !== null}
              >
                {t(step.operation === "export_split" ? "export.split" : "export.run")}
              </button>
              {#if result !== undefined}
                <StatusLine status={result.status} locale={locale} />
                {#if result.status === "FAILED"}
                  {@const reason = failureReason(result)}
                  {#if reason !== ""}
                    <p class="operation-error" role="alert">{t("result.failureReason")} {escapeText(reason)}</p>
                  {/if}
                  {#if result.findings.length > 0}
                    <Findings findings={result.findings} bind:page={findingPage} locale={locale} />
                  {/if}
                  {#if result.next_actions.length > 0}
                    <div class="recovery">
                      <strong>{t("result.nextActions")}</strong>
                      <ul>
                        {#each result.next_actions as action}
                          <li>{t(`action.${action}`)}</li>
                        {/each}
                      </ul>
                    </div>
                  {/if}
                {/if}
                {#if result.artifacts.archive !== undefined}
                  <p>{t("export.archiveWritten", { bytes: result.artifacts.archive.bytes })}</p>
                  <p class="subtitle">{t("export.archiveContents")}</p>
                  <p>{t("export.hash", { hash: result.artifacts.archive.sha256 })}</p>
                {/if}
                {#if result.artifacts.merged !== undefined}
                  <p>{t("export.written", { bytes: result.artifacts.merged.bytes })}</p>
                  <p>{t("export.hash", { hash: result.artifacts.merged.sha256 })}</p>
                {/if}
                {#if result.artifacts.files !== undefined}
                  <ul class="document-list">
                    {#each Object.entries(result.artifacts.files) as [name, artifact]}
                      <li><span>{escapeText(name)} · {artifact.bytes} B</span></li>
                    {/each}
                  </ul>
                {/if}
              {/if}
            {/if}

            {#if step.id === 2 || step.id === 3 || step.id === 4}
              <button
                onclick={() => run(step.operation)}
                aria-disabled={!canRun(workspace, step.operation) || $session.running !== null}
                disabled={!canRun(workspace, step.operation) || $session.running !== null}
              >
                {t(`step.${step.id}.title`)}
              </button>
            {/if}
            {#if $session.running === step.operation}
              <p class="subtitle">{t("gate.cancelLate")}</p>
            {/if}
          </div>
        </details>
      </li>
    {/each}
  </ol>

  {#if $session.memoryBytes > 0}
    <p class="memory">{interpolate(t("app.memory"), { bytes: $session.memoryBytes })}</p>
  {/if}
</div>
