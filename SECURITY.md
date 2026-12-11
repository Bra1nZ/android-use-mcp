# Security policy

## Reporting

Please use GitHub's private vulnerability reporting on this repository
(Security → Report a vulnerability). Do not open a public issue for a report
that includes a working exploit, a device serial, or personal data.

Expect an acknowledgement within a few days. This is a personal project, not a
company with an SLA.

## Scope

In scope:

- the MCP server and its ADB wrapper;
- discovery, selection, and pairing logic;
- input validation that prevents ADB from receiving unintended arguments;
- anything that could make the bridge control the wrong device or leak data
  beyond the local machine.

Out of scope:

- ADB itself and the Android platform;
- a compromised agent, host, or phone;
- physical access and lock-screen bypass;
- the DPI-bypass case study, which documents a third-party setup.

## Threat model

The bridge is a local developer tool with the reach of an ADB-connected
operator. It is not a sandbox, a policy engine, or an authorization boundary.

It reduces accidental damage by:

- keeping an arbitrary shell tool out of the MCP catalog;
- validating package and activity names;
- rejecting non-ASCII input and ambiguous targets;
- expiring element refs after each action;
- writing screenshots locally instead of returning image bytes;
- refusing to adopt an unknown phone when a remembered one exists;
- listening on stdio only.

It does not protect against:

- prompt injection from UI text, notifications, or web pages;
- a malicious app on the phone;
- a malicious or careless agent with access to the server;
- data shown on screen (the tree and logcat are not redacted);
- a user who grants ADB access to an untrusted machine.

Do not expose this server over a network. Do not run it against a device that
holds data you would not show to the agent.
