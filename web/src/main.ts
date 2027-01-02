import App from "./app.svelte";
import { mount } from "svelte";
import { boot } from "./state/session";

const target = document.getElementById("app");
if (target === null) throw new Error("missing #app mount target");

// Created before mounting, from module scope: a worker's message callback inherits the execution
// context of wherever its listener was registered, and Svelte rolls back mutations made inside a
// scope when that scope ends.  Registering it inside the component would silently discard results.
boot();

mount(App, { target });
