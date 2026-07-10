# V3 Decisions

Status: Active
Date: 2026-07-06

This document records accepted decisions for `runtime-validation-runner-v3`.
Update it whenever the v3 direction changes.

## Accepted Decisions

| ID | Decision | Selected option | Rationale |
| --- | --- | --- | --- |
| V3-D001 | Bridge communication | Local WebSocket + JSON-RPC | Supports observe-plan-act loops, bidirectional state, logs, waits, and easier cross-language debugging than named pipes. |
| V3-D002 | MVP risk level | Low-risk and recoverable operations only | Validates the automation loop without taking on destructive workflow risk in the first version. |
| V3-D003 | First UI target | QML / Qt Quick first | Bridge has the highest value where QML is not exposed as stable native Windows controls. |
| V3-D004 | Agent execution | Agent may operate the real application one step at a time | Proves the core goal while keeping every action gated by preconditions, postconditions, and trace evidence. |
| V3-D005 | Scenario format | YAML | Human-reviewable, friendly to PR diffs, and still compatible with strict schema validation. |
| V3-D006 | Evidence default | Redacted summary by default; restricted evidence on failure | Balances diagnosis with data exposure risk. Screenshots, tree dumps, and logs are local restricted artifacts unless explicitly sanitized. |
| V3-D007 | Login scope | Support ordinary username/password login in MVP | Covers a realistic first workflow while keeping MFA, CAPTCHA, and external identity challenges out of the first version. |
| V3-D008 | Test data cleanup | Require scenario-owned test data plus explicit cleanup or final-state assertion | Keeps low-risk writes recoverable and prevents silent environment pollution. |
| V3-D009 | Runner implementation language | Python | Fits the current repository, enables fast fixture-driven prototyping, and keeps YAML/schema/evidence/testing work straightforward. |
| V3-D010 | Qt bridge implementation | C++/Qt module plus QML conventions | Gives direct access to QQmlApplicationEngine, QObject/QQuickItem trees, properties, and signals while keeping QML intrusion limited to stable identifiers and page state. |
| V3-D011 | CI and validation scope | Fixture CI first, then required live Qt validation | Fixture CI proves protocol, schema, runner, agent loop, and evidence behavior quickly. After fixture validation passes, live Qt validation is required before acceptance or release. |
| V3-D012 | LLM integration shape | Skill main entry plus optional SubAgents and an independent Python runner | Skill carries workflow, safety rules, templates, and runner invocation. SubAgents may explore, review, or diagnose, but the Python runner and Qt bridge remain the automation engine. |
| V3-D013 | Initial SubAgent roles | `scenario-explorer`, `safety-reviewer`, and `failure-diagnoser` | Covers path exploration, safety review, and failure diagnosis without giving SubAgents responsibility for the bottom-level automation engine. |
| V3-D014 | Runner CLI shape | Seven core commands: `validate`, `observe`, `act`, `explore`, `run`, `export`, and `review` | Covers schema/policy validation, bridge observation, single-step action, natural-language exploration, deterministic scenario execution, trace-to-YAML export, and deterministic promotion to reviewed. |
| V3-D015 | Consumer artifact layout | Consumer-owned `runtime-validation/` directory | Keeps runner generic while scenarios, locators, fixtures, runtime config, and review metadata evolve with the tested Qt application. |
| V3-D016 | Starter templates | Provide templates in v3; reviewed instances live in consumer-owned `runtime-validation/` | Reduces onboarding friction without coupling the runner repository to application-specific artifacts. |
| V3-D017 | Review model | `safety-reviewer` SubAgent plus runner `review` command | The SubAgent performs semantic safety review and explains findings. The deterministic runner command enforces machine gates and writes `review.state: reviewed`. |
| V3-D018 | Review evidence gate | Require successful trace, safety-reviewer report, and fixture/live locator uniqueness proof | Prevents YAML-only promotion and ensures reviewed scenarios have execution evidence, semantic safety review, and deterministic target identity. |
| V3-D019 | Fixture-reviewed CI scope | Fixture-reviewed scenarios may enter fixture CI, but release/live acceptance requires a live Qt success record | Preserves fast deterministic validation while preventing fake bridge evidence from standing in for real application proof. |
| V3-D020 | JSON-RPC protocol | JSON-RPC 2.0 plus v3 error-code extensions | Uses a standard request/response envelope while keeping room for v3-specific automation errors and bridge events. |

## Open Decisions

| ID | Question | Current default |
| --- | --- | --- |
