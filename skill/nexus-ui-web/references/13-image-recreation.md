# 13 Image Recreation

## When to use

Use this reference when the user asks you to create, recreate, or adjust a Blender add-on web interface from a reference image, screenshot, or design mockup. This is a visual mode layered onto a quick demo, a from-scratch add-on, or continued development; it is not a reason to create a new add-on. Determine the target project first according to `SKILL.md`.

If the goal is to run the original website, use [14](14-web-migration.md). An attached screenshot can document the expected appearance. If it is the only source, ask for a URL or web project.

## 1. Choose a mode

- **Reference design**: Borrow the style and structure, with adjustments allowed for the intended use.
- **Strict recreation**: Treat the image as the visual source of truth. Do not restyle, beautify, replace the layout, or change proportions without the user’s agreement.

“Strict recreation,” “recreate this image,” “make it as consistent as possible,” “high fidelity,” and “turn this image into an interface” indicate strict recreation. “Reference the style,” “borrow the layout,” “a similar feel,” and “use this as inspiration” indicate reference design. If the user provides only an image and says “make an interface,” and the two interpretations would materially change the result, ask once which mode they want. If they also say “you decide” without specifying a mode, use reference design by default.

Continue using the chosen mode for later changes to the same interface unless the user explicitly switches modes; separate parts of the interface may use different modes. The mode changes visual constraints for the current interface only; it does not change the target add-on, existing structure, or authorization scope.

Natural-language recognition is the default; users do not need to remember a command. When an explicit invocation is needed, use syntax supported by the current agent, for example:

```text
$nexus-ui-web Recreate this reference image precisely as an interactive Blender add-on demo.
$nexus-ui-web Recreate this image precisely in my current add-on. Continue modifying the existing project; do not create a new add-on.
```

## 2. Determine the conclusion from available capabilities

- When you can reliably view images and screenshots and operate the window: perform the complete implementation and lightweight comparison loop.
- When you can view the image but cannot operate reliably: implement and run the static check, leave Blender and the window open, and leave real interaction acceptance to the user.
- When you cannot reliably view the image: do not take responsibility for a strict recreation. Create an initial version from the user’s description and clearly mark the visual result as pending acceptance.
- Additional image, browser, or screenshot tools may be used, but they must not become mandatory dependencies for every agent.

Before calling image generation, image editing, or browser screenshot tools, determine the artifact directory according to [SKILL.md “Managing Downloads and Build Artifacts”](../SKILL.md#4-manage-downloads-and-build-artifacts). Any original generated image, edited result, implementation screenshot, or comparison image that must be retained must be written explicitly into that directory; do not rely on the agent session or a tool’s default output location. When a tool returns only an internal cached result, copy the final asset needed for continued development into the artifact directory. Crops or resized intermediate files needed only for the current review and discarded afterward may use the system temporary directory.

Insufficient capability lowers the acceptance conclusion; it must not be replaced with a no-error resource check, pixel statistics, or guesswork presented as real visual or interaction verification.

## 3. Break it down before implementing

Prefer the original image and do not depend on a compressed preview from the chat. Confirm the target window size, scale, initial state, and whether other sizes must be supported. Ask focused questions only when missing assets, fonts, or states would materially change the result.

For each key judgment, internally distinguish three categories: clearly visible in the image, reasonably inferred from interface semantics, and impossible to confirm. In strict recreation, visible facts have highest priority. Use inferences only to complete interactions and states that are not shown; they must not rewrite a visual result that is already clear in the image. Do not produce a separate report or task file for this classification.

Before implementation, internally organize:

- The effective image area and any outer whitespace that must be cropped;
- Main regions, positions, widths, heights, spacing, and alignment;
- Colors, typeface, weight, corner radius, borders, and shadows;
- Image crops, stacking order, selected state, and disabled state;
- Every visible piece of text, image, icon, and control, including easy-to-miss trailing indicators, separators, background textures, decoration, scroll regions, crop boundaries, and hidden content.

Complete the canvas, regions, and overall proportions first, then handle controls, text, assets, and detail. Keep the target project’s existing structure and frontend path; do not create a parallel project or expand the feature scope for one image. Keep existing features and confirmed Blender operations connected to actual Blender behavior; do not turn them into simulations just because the visual changes.

## 4. Assets and icons

Use this order: the user’s original assets → assets already in the target project → AI-recreated simple icons in SVG → original crops or suitable bitmaps for complex illustrations or people → approximate assets that have been explained to the user.

Icons with clear outlines—close, mute, arrows, checkmarks, clocks, downloads, and so on—are good candidates for SVG. Match the canvas proportions, line width, caps, joins, colors, whitespace, and state changes. Do not substitute emoji, unrelated icons, or crude placeholders for icons that can reasonably be recreated. Do not redraw people, complex brand marks, or detailed illustrations in SVG by force.

## 5. Make controls real controls

Identify buttons, icon buttons, labels, dropdowns, selectable cards, toggles, checkboxes, radio buttons, sliders, inputs, scroll areas, and the primary action entries. Controls that visibly perform an operation, make a selection, or change state must not be appearance-only; do not force click behavior onto purely decorative elements.

Before implementation, determine the feedback and resulting state for every element judged interactive—for example, pressed feedback, selection toggle, expand/collapse, value change, or text input. Multiple controls in the same flow must share one small, complete state relationship; they must not each have only a click animation or a notice. This interaction inventory exists only to prevent omissions; do not create a permanent document for it.

- Use the correct button, input, or selection semantics rather than disguising them as ordinary containers;
- Provide hover, focus, pressed, selected, expanded, or closed states according to the image and semantics;
- Make local states such as card selection, tags, mute, checkboxes, and sliders actually toggle and show visible feedback;
- Link related states such as selection, execution, progress, claimability, and completion according to the interface semantics. A selection control must not pretend that a task is complete. A dialog must be confirmable or closable, and a completed operation must not be repeatable without conditions;
- After a dropdown, menu, dialog, or overlay opens, it must contain visible, operable content; empty overlays are forbidden;
- When the intended behavior of an operation is unclear, provide safe local feedback and explain that it is simulated. Wire existing or confirmed behavior to Blender using reference 20; do not turn it into fake feedback merely because it depends on Blender data;
- Do not invent complex behavior that cannot be reliably inferred. Implement the reasonable minimum complete state relationship and explain the boundary.

A reference-design quick demo follows the real-operation requirement in reference 11. A strict recreation does not add buttons, change wording, or assign unrelated behavior merely to satisfy demo defaults. When an existing control’s semantics and task purpose clearly correspond, connect it to Blender; otherwise keep the page interaction and explain its scope. Do not omit functionality the user explicitly requested; ask first when it conflicts with the visual constraints. Any newly added demo operation must be user-triggered, not run automatically during loading or visual comparison; preserve the established trigger for existing behavior.

## 6. Close path

Other buttons in the reference image must not masquerade as a close control. During a strict recreation, when the source image has no close control and the add-on already has a clear external entry, the page may omit a made-up close button. The external entry must be a real toggle: clicking it when the window is closed opens it, and clicking it again when open closes it. Do not use `replace_existing=True` to close the old window and immediately reopen it.

A quick demo uses the template’s Sidebar (N-panel) toggle. Continued development follows the add-on’s own entry and established behavior; use it instead of a page close only when the entry is already a toggle or the user agrees to change it to one. When these conditions are not met, retain a low-disruption page close entry that does not damage the main visual.

Use the page check with `--allow no-close` only when the conditions above are met:

```bash
python3 <skill-directory>/scripts/check_page.py <add-on-directory> --allow no-close
```

The exemption means only that the source image intentionally has no page close control; it does not prove that the window can close. In Blender, follow reference 30 to actually verify that the same external entry opens, closes, and opens the window again.

## 7. Lightweight comparison loop

The first implementation screenshot is comparison input, not an acceptance result. By default, complete at least one “align → identify the main differences → fix them together → confirm again” pass:

1. Finish the first version. A browser may be used for rough adjustment, but acceptance screenshots must come from Blender in a normal user environment and be saved according to this reference’s artifact-directory rules;
2. Align the reference and implementation at the same size, scale, content, and state. When the tools allow it, put both into one comparison view instead of relying on memory;
3. Inspect the full image first and count missing or extra elements, then identify the three differences with the greatest impact. Add only 1–3 key local crops when text, icons, or dense controls cannot be seen clearly in the full image;
4. When reliable interaction capability is available, check each clearly interactive control for focus, pressed or selected feedback, and expanded content that is nonempty, operable, and collapsible. Operate controls that change the Blender scene or selection only with actual execution authorization; otherwise leave them for the user to accept. For a control whose intended behavior cannot be inferred, provide at least safe local visible feedback;
5. Take another screenshot after the concentrated fixes and confirm the result. Do not end a strict recreation without a post-fix confirmation.

If the post-fix result still has structural errors, missing elements, obvious proportion or visual-quality differences, broken core controls, or blank dialogs, perform another pass. A static check cannot replace visual fixes. Stop when only font antialiasing, environment rendering differences, or one- or two-pixel polish remains. Compare in this order: missing elements and overall proportions → position and size → typeface wrapping → colors, borders, hierarchy, and visual texture → asset crops → interaction, overflow, and scrolling. A difference image is only a locating aid and cannot determine acceptance by itself.

## 8. Final acceptance and wording

In Blender started normally with the user add-on environment complete, check according to available capabilities: the page is nonempty, its size and initial state are correct, primary content is not accidentally clipped, scrolling works, clearly interactive controls provide feedback, hidden content is nonempty and collapsible, and the close path actually works.

When interaction capability is unreliable, do not synthesize uncertain clicks. Leave Blender and the window open and hand the relevant items to the user. Without real comparison evidence, do not claim “99%,” “pixel-level,” “completely identical,” or “high-fidelity acceptance completed.” Distinguish between the page being implemented, the visual being checked, interactions being verified, and items pending user acceptance.
