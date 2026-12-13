import{c as o,l as n,j as m,e as f}from"./index-r-puCcuo.js";/**
 * @license lucide-react v0.469.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const p=o("ChevronRight",[["path",{d:"m9 18 6-6-6-6",key:"mthhwq"}]]);/**
 * @license lucide-react v0.469.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const x=o("FolderPlus",[["path",{d:"M12 10v6",key:"1bos4e"}],["path",{d:"M9 13h6",key:"1uhe8q"}],["path",{d:"M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z",key:"1kt360"}]]);/**
 * @license lucide-react v0.469.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const y=o("Pencil",[["path",{d:"M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z",key:"1a8usu"}],["path",{d:"m15 5 4 4",key:"1mk7zo"}]]);function k({onConfirm:r,children:s,confirmLabel:i="Confirm?",disabled:u,className:c,title:d}){const[a,e]=n.useState(!1),t=n.useRef(void 0);return n.useEffect(()=>()=>window.clearTimeout(t.current),[]),m.jsx("button",{type:"button",disabled:u,title:d,className:f("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs transition-colors disabled:opacity-50",a?"bg-danger/15 font-medium text-danger":"text-muted-foreground hover:text-danger",c),onBlur:()=>e(!1),onKeyDown:l=>{l.key==="Escape"&&e(!1)},onClick:()=>{if(a){window.clearTimeout(t.current),e(!1),r();return}e(!0),window.clearTimeout(t.current),t.current=window.setTimeout(()=>e(!1),4e3)},children:a?i:s})}export{k as C,x as F,y as P,p as a};
