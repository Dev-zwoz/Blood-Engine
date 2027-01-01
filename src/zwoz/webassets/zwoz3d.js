"use strict";
/* Zwoz 3D runtime: the `game3d` builtin module, backed by Three.js.
 *
 * Loaded after three.min.js and zwoz_runtime.js. Zwoz code uses it via:
 *     import "game3d" as g;
 *     g.setup();
 *     let cube = g.cube(1, [255, 80, 80]);
 *     g.add(cube);
 *     g.on_tick(fn(dt, t) { cube.rotate([0, dt, 0]); });
 *     g.run();
 *
 * Meshes are added to the scene automatically when created; use
 * g.remove(obj) to take them out. Call g.setup() before creating objects.
 */

(function () {
    if (typeof window === "undefined" && typeof globalThis === "undefined") return;

    const dictGet = (d, key) => (d && d.map && d.map.has(key) ? d.map.get(key) : undefined);

    let renderer = null;
    let scene = null;
    let camera = null;
    let rafId = null;
    let tickFns = [];
    let keysDown = new Set();
    let mousePos = [0, 0];
    let startTime = 0;
    let lastTime = 0;
    let camTarget = [0, 0, 0];
    let resizeHandler = null;

    function err(message, line, col) {
        throw new __ZError(message, line === undefined ? null : line, col === undefined ? null : col);
    }

    function requireThree(fname, line, col) {
        const T = (typeof window !== "undefined" && window.THREE) || globalThis.THREE;
        if (!T) err("game3d requires Three.js (include three.min.js before zwoz3d.js)", line, col);
        return T;
    }

    function requireScene(fname, line, col) {
        requireThree(fname, line, col);
        if (!scene) err(`${fname}() called before g.setup()`, line, col);
    }

    function numArg(fname, v, line, col) {
        if (typeof v !== "number") {
            err(`${fname}() expects a number, got ${__ztypename(v)}`, line, col);
        }
        return v;
    }

    function vec3Arg(fname, v, line, col) {
        if (!Array.isArray(v) || v.length !== 3 || v.some((x) => typeof x !== "number")) {
            err(`${fname}() expects a [x, y, z] list of numbers`, line, col);
        }
        return v;
    }

    function toColor(c, fname, line, col) {
        const T = requireThree(fname, line, col);
        if (typeof c === "string") return new T.Color(c);
        if (typeof c === "number") return new T.Color(Math.trunc(c) >>> 0);
        if (Array.isArray(c) && c.length === 3 && c.every((x) => typeof x === "number")) {
            const clamp01 = (x) => Math.min(1, Math.max(0, x / 255));
            return new T.Color(clamp01(c[0]), clamp01(c[1]), clamp01(c[2]));
        }
        err(`${fname}() color must be [r, g, b], a hex int, or a string like "#ff8800" (got ${__ztypename(c)})`, line, col);
    }

    function colorToList(color) {
        return [
            Math.round(color.r * 255),
            Math.round(color.g * 255),
            Math.round(color.b * 255),
        ];
    }

    // -- wrapper objects -----------------------------------------------------

    class GObj {
        constructor(kind, object3d) {
            this.__zTypeName = kind;
            this.__gobj = object3d;
            this.kind = kind;
        }
        rotate(amount) {
            const v = vec3Arg("rotate", amount);
            this.__gobj.rotation.x += v[0];
            this.__gobj.rotation.y += v[1];
            this.__gobj.rotation.z += v[2];
            return this;
        }
        move(delta) {
            const v = vec3Arg("move", delta);
            this.__gobj.position.x += v[0];
            this.__gobj.position.y += v[1];
            this.__gobj.position.z += v[2];
            return this;
        }
        look_at(target) {
            const v = vec3Arg("look_at", target);
            this.__gobj.lookAt(v[0], v[1], v[2]);
            return this;
        }
    }

    function defineVec_prop(name, getVec, setVec) {
        Object.defineProperty(GObj.prototype, name, {
            get() { return getVec(this.__gobj); },
            set(v) { setVec(this.__gobj, vec3Arg(name, v)); },
            enumerable: true,
            configurable: true,
        });
    }
    defineVec_prop("position",
        (o) => [o.position.x, o.position.y, o.position.z],
        (o, v) => o.position.set(v[0], v[1], v[2]));
    defineVec_prop("rotation",
        (o) => [o.rotation.x, o.rotation.y, o.rotation.z],
        (o, v) => o.rotation.set(v[0], v[1], v[2]));
    defineVec_prop("scale",
        (o) => [o.scale.x, o.scale.y, o.scale.z],
        (o, v) => o.scale.set(v[0], v[1], v[2]));

    Object.defineProperty(GObj.prototype, "color", {
        get() {
            const t = this.__gobj;
            if (t.material && t.material.color) return colorToList(t.material.color);
            if (t.color && t.color.isColor) return colorToList(t.color);
            err("this object has no color");
        },
        set(v) {
            const t = this.__gobj;
            const c = toColor(v, "color");
            if (t.material && t.material.color) t.material.color.copy(c);
            else if (t.color && t.color.isColor) t.color.copy(c);
            else err("this object has no color");
        },
        enumerable: true,
        configurable: true,
    });

    Object.defineProperty(GObj.prototype, "wireframe", {
        get() {
            const m = this.__gobj.material;
            return !!(m && m.wireframe);
        },
        set(v) {
            const m = this.__gobj.material;
            if (!m) err("this object has no material to make wireframe");
            m.wireframe = __ztruthy(v);
        },
        enumerable: true,
        configurable: true,
    });

    // -- bones and rigs --------------------------------------------------------

    // Every THREE.Bone we create is registered here so rigs can recover the
    // same wrapper object users already hold (identity matters for ==).
    const boneWrappers = new Map();

    class BoneObj extends GObj {
        attach(child) {
            if (!(child instanceof GObj)) {
                err(`attach() expects a game3d object, got ${__ztypename(child)}`);
            }
            this.__gobj.attach(child.__gobj);
            return child;
        }
    }

    class RigObj extends GObj {
        bone(name) {
            for (const b of this.__boneList) {
                if (b.__gobj.name === name) return b;
            }
            err(`rig has no bone named '${name}'`);
        }
        bone_names() {
            return this.__boneList.map((b) => b.__gobj.name);
        }
    }

    function collectBones(rootBoneObj) {
        const out = [];
        const stack = [rootBoneObj.__gobj];
        while (stack.length > 0) {
            const node = stack.shift();
            const wrapper = boneWrappers.get(node);
            if (wrapper) out.push(wrapper);
            for (const child of node.children) {
                if (child.isBone) stack.push(child);
            }
        }
        return out;
    }

    // -- setup / scene management ---------------------------------------------

    function stopLoop() {
        if (rafId !== null) {
            cancelAnimationFrame(rafId);
            rafId = null;
        }
    }

    function setup(args, line, col) {
        const T = requireThree("setup", line, col);
        __zarity("setup", args, 0, 1, line, col);
        const opts = args.length === 1 ? args[0] : null;
        if (opts !== null && !(opts instanceof __ZDict)) {
            err(`setup() expects a dict of options, got ${__ztypename(opts)}`, line, col);
        }

        stopLoop();
        tickFns = [];
        keysDown = new Set();
        mousePos = [0, 0];
        camTarget = [0, 0, 0];

        const container =
            (typeof document !== "undefined" && document.getElementById("zwoz-app")) || null;

        let width = dictGet(opts, "width");
        let height = dictGet(opts, "height");
        if (typeof width !== "number" || width <= 0) {
            width = container && container.clientWidth > 0 ? container.clientWidth : 800;
        }
        if (typeof height !== "number" || height <= 0) {
            height = container && container.clientHeight > 0 ? container.clientHeight : 600;
        }
        const bg = dictGet(opts, "background");

        renderer = new T.WebGLRenderer({ antialias: true });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(width, height);
        const parent = container || (typeof document !== "undefined" ? document.body : null);
        if (!parent) err("setup() could not find a DOM element to attach the canvas to", line, col);
        // Remove a previous game canvas (playground re-runs).
        const oldCanvas = parent.querySelector("canvas[data-zwoz-game]");
        if (oldCanvas) oldCanvas.remove();
        renderer.domElement.setAttribute("data-zwoz-game", "1");
        renderer.domElement.style.display = "block";
        parent.appendChild(renderer.domElement);

        scene = new T.Scene();
        scene.background = bg !== undefined ? toColor(bg, "setup", line, col) : new T.Color(0x141826);
        globalThis.__zwozScene = scene; // handy for debugging/tests

        camera = new T.PerspectiveCamera(60, width / height, 0.1, 1000);
        camera.position.set(6, 5, 9);
        camera.lookAt(0, 0, 0);

        const ambient = new T.AmbientLight(0xffffff, 0.55);
        scene.add(ambient);
        const sun = new T.DirectionalLight(0xffffff, 0.95);
        sun.position.set(5, 10, 7);
        scene.add(sun);

        renderer.domElement.addEventListener("mousemove", (e) => {
            const rect = renderer.domElement.getBoundingClientRect();
            mousePos = [e.clientX - rect.left, e.clientY - rect.top];
        });

        if (resizeHandler) window.removeEventListener("resize", resizeHandler);
        resizeHandler = () => {
            if (!renderer || !camera) return;
            const w = container && container.clientWidth > 0 ? container.clientWidth : window.innerWidth;
            const h = container && container.clientHeight > 0 ? container.clientHeight : window.innerHeight;
            if (w > 0 && h > 0) {
                camera.aspect = w / h;
                camera.updateProjectionMatrix();
                renderer.setSize(w, h);
            }
        };
        window.addEventListener("resize", resizeHandler);
        return null;
    }

    function makeMesh(fname, geometry, colorArg, line, col, rotateFlat) {
        requireScene(fname, line, col);
        const T = requireThree(fname, line, col);
        const color = colorArg !== undefined
            ? toColor(colorArg, fname, line, col)
            : new T.Color(0xffffff);
        const mesh = new T.Mesh(geometry, new T.MeshStandardMaterial({
            color, roughness: 0.65, metalness: 0.05,
        }));
        if (rotateFlat) mesh.rotation.x = -Math.PI / 2;
        scene.add(mesh);
        return new GObj("mesh", mesh);
    }

    function checkObj(fname, v, line, col) {
        if (!(v instanceof GObj)) {
            err(`${fname}() expects a game3d object, got ${__ztypename(v)}`, line, col);
        }
        return v;
    }

    // -- custom meshes and skinning --------------------------------------------

    function buildGeometry(vertices, faces, fname, line, col) {
        const T = requireThree(fname, line, col);
        if (!Array.isArray(vertices) || vertices.length === 0) {
            err(`${fname}() needs a non-empty list of [x, y, z] vertices`, line, col);
        }
        if (!Array.isArray(faces) || faces.length === 0) {
            err(`${fname}() needs a non-empty list of faces (vertex index lists)`, line, col);
        }
        const pos = [];
        vertices.forEach((v, i) => {
            const p = vec3Arg(fname, v, line, col);
            pos.push(p[0], p[1], p[2]);
            void i;
        });
        const idx = [];
        faces.forEach((face, fi) => {
            if (!Array.isArray(face) || face.length < 3) {
                err(`${fname}() face ${fi} must list at least 3 vertex indexes`, line, col);
            }
            for (const i of face) {
                if (typeof i !== "number" || !Number.isInteger(i) || i < 0 || i >= vertices.length) {
                    err(`${fname}() face ${fi} has invalid vertex index ${__zstringify(i, false)}`, line, col);
                }
            }
            for (let k = 1; k + 1 < face.length; k++) idx.push(face[0], face[k], face[k + 1]);
        });
        const geo = new T.BufferGeometry();
        geo.setAttribute("position", new T.Float32BufferAttribute(pos, 3));
        geo.setIndex(idx);
        geo.computeVertexNormals();
        return geo;
    }

    function customMaterial(fname, colorArg, line, col) {
        const T = requireThree(fname, line, col);
        const color = colorArg !== undefined
            ? toColor(colorArg, fname, line, col)
            : new T.Color(0xffffff);
        return new T.MeshStandardMaterial({
            color, roughness: 0.65, metalness: 0.05, side: T.DoubleSide,
        });
    }

    function checkRig(fname, v, line, col) {
        if (!(v instanceof RigObj)) {
            err(`${fname}() expects a rig from g.rig(), got ${__ztypename(v)}`, line, col);
        }
        return v;
    }

    function resolveBoneIndex(rig, ref, fname, line, col) {
        let boneObj = null;
        if (typeof ref === "string") {
            boneObj = rig.__boneList.find((b) => b.__gobj.name === ref) || null;
        } else if (ref instanceof BoneObj) {
            boneObj = rig.__boneList.includes(ref) ? ref : null;
        }
        if (!boneObj) {
            err(`${fname}(): bone ${__zstringify(ref, false)} is not part of this rig`, line, col);
        }
        return rig.__boneList.indexOf(boneObj);
    }

    // Build skinIndex/skinWeight arrays. `weightsSpec` is per-vertex lists of
    // [bone, weight] pairs, or the string "auto" (nearest bones, smooth falloff).
    function buildSkinData(rig, vertices, weightsSpec, fname, line, col) {
        const skinIndex = new Uint16Array(vertices.length * 4);
        const skinWeight = new Float32Array(vertices.length * 4);

        function writeVertex(vi, pairs) {
            // pairs: [ [boneIndex, weight], ... ] with weight > 0
            const kept = pairs
                .filter((p) => p[1] > 0)
                .sort((a, b) => b[1] - a[1])
                .slice(0, 4);
            if (kept.length === 0) {
                err(`${fname}(): vertex ${vi} has no bone weights`, line, col);
            }
            let sum = 0;
            for (const p of kept) sum += p[1];
            kept.forEach((p, slot) => {
                skinIndex[vi * 4 + slot] = p[0];
                skinWeight[vi * 4 + slot] = p[1] / sum;
            });
        }

        if (weightsSpec === "auto") {
            const T = requireThree(fname, line, col);
            scene.updateMatrixWorld(true);
            const bonePos = rig.__boneList.map((b) => {
                const v = new T.Vector3();
                b.__gobj.getWorldPosition(v);
                return v;
            });
            vertices.forEach((v, vi) => {
                const p = vec3Arg(fname, v, line, col);
                const dists = bonePos.map((bp, bi) => {
                    const dx = p[0] - bp.x, dy = p[1] - bp.y, dz = p[2] - bp.z;
                    return [bi, 1 / (dx * dx + dy * dy + dz * dz + 1e-6)];
                });
                writeVertex(vi, dists);
            });
        } else {
            if (!Array.isArray(weightsSpec) || weightsSpec.length !== vertices.length) {
                err(`${fname}() weights must be a list with one entry per vertex`, line, col);
            }
            weightsSpec.forEach((perVertex, vi) => {
                if (!Array.isArray(perVertex) || perVertex.length === 0) {
                    err(`${fname}(): weights for vertex ${vi} must be a non-empty list of [bone, weight] pairs`, line, col);
                }
                const pairs = perVertex.map((pair) => {
                    if (!Array.isArray(pair) || pair.length !== 2) {
                        err(`${fname}(): weight for vertex ${vi} must be a [bone, weight] pair`, line, col);
                    }
                    const bi = resolveBoneIndex(rig, pair[0], fname, line, col);
                    const w = pair[1];
                    if (typeof w !== "number" || w < 0) {
                        err(`${fname}(): weight for vertex ${vi} must be a non-negative number`, line, col);
                    }
                    return [bi, w];
                });
                writeVertex(vi, pairs);
            });
        }
        return { skinIndex, skinWeight };
    }

    function makeSkinned(rig, vertices, faces, weightsSpec, colorArg, fname, line, col) {
        requireScene(fname, line, col);
        const T = requireThree(fname, line, col);
        scene.updateMatrixWorld(true); // bind pose must be current
        const { skinIndex, skinWeight } = buildSkinData(rig, vertices, weightsSpec, fname, line, col);
        const geo = buildGeometry(vertices, faces, fname, line, col);
        geo.setAttribute("skinIndex", new T.Uint16BufferAttribute(skinIndex, 4));
        geo.setAttribute("skinWeight", new T.Float32BufferAttribute(skinWeight, 4));
        const mesh = new T.SkinnedMesh(geo, customMaterial(fname, colorArg, line, col));
        mesh.frustumCulled = false; // bones can move vertices outside bind bounds
        scene.add(mesh);
        mesh.updateMatrixWorld(true);
        const skeleton = new T.Skeleton(rig.__boneList.map((b) => b.__gobj));
        mesh.bind(skeleton);
        if (mesh.normalizeSkinWeights) mesh.normalizeSkinWeights();
        return new GObj("mesh", mesh);
    }

    // -- keyboard --------------------------------------------------------------

    const FRIENDLY_KEYS = {
        left: "arrowleft", right: "arrowright", up: "arrowup", down: "arrowdown",
        space: "space",
    };

    function friendlyToCode(name) {
        const lower = String(name).toLowerCase();
        if (FRIENDLY_KEYS[lower]) return FRIENDLY_KEYS[lower];
        if (lower.length === 1 && /[a-z]/.test(lower)) return "key" + lower;
        if (lower.length === 1 && /[0-9]/.test(lower)) return "digit" + lower;
        return lower;
    }

    function codeToFriendly(code) {
        for (const [friendly, c] of Object.entries(FRIENDLY_KEYS)) {
            if (c === code) return friendly;
        }
        if (code.startsWith("key") && code.length === 4) return code.slice(3);
        if (code.startsWith("digit") && code.length === 6) return code.slice(5);
        return code;
    }

    if (typeof window !== "undefined") {
        window.addEventListener("keydown", (e) => keysDown.add(e.code.toLowerCase()));
        window.addEventListener("keyup", (e) => keysDown.delete(e.code.toLowerCase()));
        window.addEventListener("blur", () => keysDown.clear());
    }

    // -- main loop -------------------------------------------------------------

    function reportTickError(e) {
        stopLoop();
        let message;
        if (e instanceof __ZError) message = e.format("<game>");
        else if (e instanceof __ZThrown) message = `uncaught throw: ${__zdisplay(e.value)}`;
        else message = e && e.message ? e.message : String(e);
        if (typeof window !== "undefined" && typeof window.__z3dErrorSink === "function") {
            window.__z3dErrorSink(message);
        } else {
            console.error(message);
        }
    }

    function frame(now) {
        rafId = requestAnimationFrame(frame);
        const dt = Math.min((now - lastTime) / 1000, 0.05);
        lastTime = now;
        const t = (now - startTime) / 1000;
        try {
            for (const fn of tickFns.slice()) {
                __zcall(fn, [dt, t], null, null);
            }
        } catch (e) {
            if (e instanceof __ZExit) { stopLoop(); return; }
            reportTickError(e);
            return;
        }
        renderer.render(scene, camera);
    }

    // -- the module --------------------------------------------------------------

    const api = {
        setup: __zbuiltin((args, l, c) => setup(args, l, c), "setup"),

        camera: __zbuiltin((args, l, c) => {
            requireScene("camera", l, c);
            __zarity("camera", args, 3, 3, l, c);
            const x = numArg("camera", args[0], l, c);
            const y = numArg("camera", args[1], l, c);
            const z = numArg("camera", args[2], l, c);
            camera.position.set(x, y, z);
            camera.lookAt(camTarget[0], camTarget[1], camTarget[2]);
            return null;
        }, "camera"),

        look_at: __zbuiltin((args, l, c) => {
            requireScene("look_at", l, c);
            __zarity("look_at", args, 1, 1, l, c);
            const v = vec3Arg("look_at", args[0], l, c);
            camTarget = v.slice();
            camera.lookAt(v[0], v[1], v[2]);
            return null;
        }, "look_at"),

        cube: __zbuiltin((args, l, c) => {
            requireScene("cube", l, c);
            __zarity("cube", args, 1, 2, l, c);
            const T = requireThree("cube", l, c);
            let sx, sy, sz;
            if (Array.isArray(args[0])) {
                const v = vec3Arg("cube", args[0], l, c);
                [sx, sy, sz] = v;
            } else {
                sx = sy = sz = numArg("cube", args[0], l, c);
            }
            return makeMesh("cube", new T.BoxGeometry(sx, sy, sz), args[1], l, c, false);
        }, "cube"),

        sphere: __zbuiltin((args, l, c) => {
            requireScene("sphere", l, c);
            __zarity("sphere", args, 1, 2, l, c);
            const T = requireThree("sphere", l, c);
            const r = numArg("sphere", args[0], l, c);
            return makeMesh("sphere", new T.SphereGeometry(r, 24, 18), args[1], l, c, false);
        }, "sphere"),

        plane: __zbuiltin((args, l, c) => {
            requireScene("plane", l, c);
            __zarity("plane", args, 2, 3, l, c);
            const T = requireThree("plane", l, c);
            const w = numArg("plane", args[0], l, c);
            const h = numArg("plane", args[1], l, c);
            return makeMesh("plane", new T.PlaneGeometry(w, h), args[2], l, c, false);
        }, "plane"),

        ground: __zbuiltin((args, l, c) => {
            requireScene("ground", l, c);
            __zarity("ground", args, 1, 2, l, c);
            const T = requireThree("ground", l, c);
            const size = numArg("ground", args[0], l, c);
            return makeMesh("ground", new T.PlaneGeometry(size, size), args[1], l, c, true);
        }, "ground"),

        cylinder: __zbuiltin((args, l, c) => {
            requireScene("cylinder", l, c);
            __zarity("cylinder", args, 3, 4, l, c);
            const T = requireThree("cylinder", l, c);
            const rt = numArg("cylinder", args[0], l, c);
            const rb = numArg("cylinder", args[1], l, c);
            const h = numArg("cylinder", args[2], l, c);
            return makeMesh("cylinder", new T.CylinderGeometry(rt, rb, h, 24), args[3], l, c, false);
        }, "cylinder"),

        cone: __zbuiltin((args, l, c) => {
            requireScene("cone", l, c);
            __zarity("cone", args, 2, 3, l, c);
            const T = requireThree("cone", l, c);
            const r = numArg("cone", args[0], l, c);
            const h = numArg("cone", args[1], l, c);
            return makeMesh("cone", new T.ConeGeometry(r, h, 24), args[2], l, c, false);
        }, "cone"),

        torus: __zbuiltin((args, l, c) => {
            requireScene("torus", l, c);
            __zarity("torus", args, 2, 3, l, c);
            const T = requireThree("torus", l, c);
            const r = numArg("torus", args[0], l, c);
            const tube = numArg("torus", args[1], l, c);
            return makeMesh("torus", new T.TorusGeometry(r, tube, 16, 40), args[2], l, c, false);
        }, "torus"),

        capsule: __zbuiltin((args, l, c) => {
            requireScene("capsule", l, c);
            __zarity("capsule", args, 2, 3, l, c);
            const T = requireThree("capsule", l, c);
            const r = numArg("capsule", args[0], l, c);
            const len = numArg("capsule", args[1], l, c);
            return makeMesh("capsule", new T.CapsuleGeometry(r, len, 6, 14), args[2], l, c, false);
        }, "capsule"),

        mesh: __zbuiltin((args, l, c) => {
            requireScene("mesh", l, c);
            __zarity("mesh", args, 2, 3, l, c);
            const T = requireThree("mesh", l, c);
            const geo = buildGeometry(args[0], args[1], "mesh", l, c);
            const m = new T.Mesh(geo, customMaterial("mesh", args[2], l, c));
            scene.add(m);
            return new GObj("mesh", m);
        }, "mesh"),

        bone: __zbuiltin((args, l, c) => {
            __zarity("bone", args, 1, 2, l, c);
            if (typeof args[0] !== "string") {
                err(`bone() expects a name string, got ${__ztypename(args[0])}`, l, c);
            }
            const T = requireThree("bone", l, c);
            const bone = new T.Bone();
            bone.name = args[0];
            const wrapper = new BoneObj("bone", bone);
            boneWrappers.set(bone, wrapper);
            if (args.length === 2) {
                if (!(args[1] instanceof BoneObj)) {
                    err(`bone() parent must be a bone, got ${__ztypename(args[1])}`, l, c);
                }
                args[1].__gobj.add(bone);
            }
            return wrapper;
        }, "bone"),

        rig: __zbuiltin((args, l, c) => {
            requireScene("rig", l, c);
            __zarity("rig", args, 1, 1, l, c);
            if (!(args[0] instanceof BoneObj)) {
                err(`rig() expects a root bone from g.bone(), got ${__ztypename(args[0])}`, l, c);
            }
            const rigObj = new RigObj("rig", args[0].__gobj);
            rigObj.__boneList = collectBones(args[0]);
            scene.add(args[0].__gobj);
            return rigObj;
        }, "rig"),

        // Manual skinning: weights[i] is a list of [bone, weight] pairs, where
        // bone is a BoneObj from the rig or its name string.
        skin: __zbuiltin((args, l, c) => {
            __zarity("skin", args, 4, 5, l, c);
            const rig = checkRig("skin", args[0], l, c);
            return makeSkinned(rig, args[1], args[2], args[3], args[4], "skin", l, c);
        }, "skin"),

        // Skinning with automatic weights: each vertex follows its nearest
        // bones (inverse-distance falloff over the 4 nearest influences).
        skin_auto: __zbuiltin((args, l, c) => {
            __zarity("skin_auto", args, 3, 4, l, c);
            const rig = checkRig("skin_auto", args[0], l, c);
            return makeSkinned(rig, args[1], args[2], "auto", args[3], "skin_auto", l, c);
        }, "skin_auto"),

        light: __zbuiltin((args, l, c) => {
            requireScene("light", l, c);
            __zarity("light", args, 3, 5, l, c);
            const T = requireThree("light", l, c);
            const x = numArg("light", args[0], l, c);
            const y = numArg("light", args[1], l, c);
            const z = numArg("light", args[2], l, c);
            const color = args.length >= 4 ? toColor(args[3], "light", l, c) : new T.Color(0xffffff);
            const intensity = args.length >= 5 ? numArg("light", args[4], l, c) : 1.0;
            const obj = new T.DirectionalLight(color, intensity);
            obj.position.set(x, y, z);
            scene.add(obj);
            return new GObj("light", obj);
        }, "light"),

        ambient: __zbuiltin((args, l, c) => {
            requireScene("ambient", l, c);
            __zarity("ambient", args, 0, 2, l, c);
            const T = requireThree("ambient", l, c);
            const color = args.length >= 1 ? toColor(args[0], "ambient", l, c) : new T.Color(0xffffff);
            const intensity = args.length >= 2 ? numArg("ambient", args[1], l, c) : 0.5;
            const obj = new T.AmbientLight(color, intensity);
            scene.add(obj);
            return new GObj("light", obj);
        }, "ambient"),

        add: __zbuiltin((args, l, c) => {
            requireScene("add", l, c);
            __zarity("add", args, 1, 1, l, c);
            const obj = checkObj("add", args[0], l, c);
            scene.add(obj.__gobj);
            return obj;
        }, "add"),

        remove: __zbuiltin((args, l, c) => {
            requireScene("remove", l, c);
            __zarity("remove", args, 1, 1, l, c);
            const obj = checkObj("remove", args[0], l, c);
            scene.remove(obj.__gobj);
            return obj;
        }, "remove"),

        on_tick: __zbuiltin((args, l, c) => {
            __zarity("on_tick", args, 1, 1, l, c);
            if (typeof args[0] !== "function") {
                err(`on_tick() expects a function, got ${__ztypename(args[0])}`, l, c);
            }
            tickFns.push(args[0]);
            return null;
        }, "on_tick"),

        run: __zbuiltin((args, l, c) => {
            requireScene("run", l, c);
            __zarity("run", args, 0, 0, l, c);
            if (rafId === null) {
                startTime = performance.now();
                lastTime = startTime;
                rafId = requestAnimationFrame(frame);
            }
            return null;
        }, "run"),

        stop: __zbuiltin((args, l, c) => {
            __zarity("stop", args, 0, 0, l, c);
            stopLoop();
            return null;
        }, "stop"),

        key_down: __zbuiltin((args, l, c) => {
            __zarity("key_down", args, 1, 1, l, c);
            if (typeof args[0] !== "string") {
                err(`key_down() expects a string, got ${__ztypename(args[0])}`, l, c);
            }
            return keysDown.has(friendlyToCode(args[0]));
        }, "key_down"),

        keys: __zbuiltin((args, l, c) => {
            __zarity("keys", args, 0, 0, l, c);
            return Array.from(keysDown).map(codeToFriendly);
        }, "keys"),

        mouse: __zbuiltin((args, l, c) => {
            __zarity("mouse", args, 0, 0, l, c);
            return mousePos.slice();
        }, "mouse"),
    };

    const mod = __zmodule("game3d", api);
    if (typeof window !== "undefined") window.__zwozGame3D = mod;
    globalThis.__zwozGame3D = mod;
})();
