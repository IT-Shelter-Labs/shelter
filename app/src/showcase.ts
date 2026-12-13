import { mount } from "svelte";
import "@fontsource-variable/inter";
import Viewer from "./components/MediaViewer.svelte";

mount(Viewer, { target: document.getElementById("viewer")! });
