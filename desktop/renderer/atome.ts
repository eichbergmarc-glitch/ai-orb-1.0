/**
 * atome.ts – "Atomes": ein lebendiges Netz aus Lichtpunkten (28.11.2026).
 *
 * Marcs Vorlage: eine leuchtende Kugel aus Knoten, die mit feinen Linien
 * verbunden sind, ein heller Kern in der Mitte, und von links und rechts
 * fliessen blau-violette Lichtstraenge hindurch, an denen kleine Dreiecke
 * treiben. Sein Wunsch dazu: "Die einzelnen Punkte sollen leuchten, sich
 * verbinden und sich bewegen, so wie wenn es lebendig waere."
 *
 * Was es lebendig macht:
 *   - Jeder Knoten wandert auf seiner Bahn (eigener Takt, eigene Phase) und
 *     atmet nach innen und aussen.
 *   - Verbindungen entstehen und loesen sich, je nachdem wie nahe sich zwei
 *     Knoten gerade kommen – das Netz baut sich staendig um.
 *   - Knoten "feuern": Sie blitzen kurz auf, und ihre Verbindungen leuchten
 *     mit. Beim Denken und Sprechen feuern sie oefter.
 *   - Der Kern pulsiert mit der Stimme, die Lichtstraenge wogen mit.
 *
 * Verhalten:
 *   - Ruhe:      langsames Drehen, sanftes Atmen, seltenes Feuern.
 *   - Zuhoeren:  heller, etwas groesser, die Straenge ziehen schneller.
 *   - Denken:    schnelleres Drehen, viel Feuern, mehr Verbindungen.
 *   - Sprechen:  Kern und Netz pulsieren mit der Lautstaerke.
 *
 * Die oeffentliche Schnittstelle ist dieselbe wie bei NebelKreis, DreiKugeln
 * und EnergyOrb. Eingeschaltet mit ``orb.darstellung: atome``.
 */

import * as THREE from "three";

import type { StateAppearance, OrbStateName } from "./states";
import type { OrbEmotionName, OrbVisualStyle } from "./energy_orb";

const PUNKT_VERTEX = /* glsl */ `
attribute vec3 aFarbe;
attribute float aGroesse;
uniform float uSkala;
uniform float uHoehe;
varying vec3 vFarbe;
void main() {
  vFarbe = aFarbe;
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mv;
  // Groesse in Welt-Einheiten: waechst mit dem Orb und dem Fenster mit.
  gl_PointSize = aGroesse * uSkala * projectionMatrix[1][1] * uHoehe * 0.5 / max(0.5, -mv.z);
}
`;

const PUNKT_FRAGMENT = /* glsl */ `
precision highp float;
varying vec3 vFarbe;
void main() {
  vec2 p = gl_PointCoord - 0.5;
  float d = length(p) * 2.0;
  if (d > 1.0) discard;
  // Heller Kern und weicher Schein - der Punkt "leuchtet".
  float kern = smoothstep(0.32, 0.0, d);
  float schein = exp(-d * d * 5.0) * 0.55;
  float a = kern + schein;
  gl_FragColor = vec4(vFarbe * a + vec3(1.0) * kern * 0.35, a);
}
`;

const CYAN = new THREE.Color(0.25, 0.86, 1.0);
const VIOLETT = new THREE.Color(0.62, 0.42, 1.0);
const ROSA = new THREE.Color(1.0, 0.78, 1.0);
const BLAU = new THREE.Color(0.28, 0.48, 1.0);

/** Farbton-Verschiebung je Gefuehl (0 = Grund). */
const GEFUEHL_WAERME: Record<string, number> = { joyful: 0.35, surprised: 0.2, relaxed: -0.15 };

interface Knoten {
  richtung: THREE.Vector3;
  radius: number;
  takt: number;
  phase: number;
  wander: THREE.Vector3;
  farbe: THREE.Color;
  groesse: number;
  feuer: number;
}

function fibonacciKugel(anzahl: number): THREE.Vector3[] {
  const punkte: THREE.Vector3[] = [];
  const winkel = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < anzahl; i++) {
    const y = 1 - (i / (anzahl - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const w = winkel * i;
    punkte.push(new THREE.Vector3(Math.cos(w) * r, y, Math.sin(w) * r));
  }
  return punkte;
}

function zufall(saat: number): () => number {
  let s = saat >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

export class Atome {
  public readonly group: THREE.Group;
  public readonly groundGroup: THREE.Group;

  private readonly netz = new THREE.Group();
  private readonly knoten: Knoten[] = [];
  private readonly aussen: number;
  private readonly lagen: THREE.Vector3[] = [];
  private readonly paare: [number, number, number][] = [];   // a, b, Grenzabstand

  private readonly punktGeo = new THREE.BufferGeometry();
  private readonly punktMat: THREE.ShaderMaterial;
  private readonly punkte: THREE.Points;
  private readonly linienGeo = new THREE.BufferGeometry();
  private readonly linien: THREE.LineSegments;

  private readonly kernGeo = new THREE.BufferGeometry();
  private readonly kern: THREE.Points;

  private readonly straenge = 26;
  private readonly strangTeile = 72;
  private readonly strangGeo = new THREE.BufferGeometry();
  private readonly strangLinien: THREE.LineSegments;
  private readonly strangDaten: { versatz: number; tiefe: number; phase: number; phase2: number; seite: number; farbe: THREE.Color }[] = [];

  private readonly funken = 70;
  private readonly funkenGeo = new THREE.BufferGeometry();
  private readonly funkenPunkte: THREE.Points;
  private readonly funkenDaten: { strang: number; x: number; tempo: number }[] = [];

  private readonly dreiecke = 9;
  private readonly dreieckGeo = new THREE.BufferGeometry();
  private readonly dreieckLinien: THREE.LineSegments;
  private readonly dreieckDaten: { strang: number; x: number; tempo: number; groesse: number; drehung: number; spin: number }[] = [];

  private readonly materialien: THREE.Material[] = [];
  private readonly grundTempo: number;
  private readonly grundHelligkeit: number;
  private readonly pixel: number;

  private eigenzeit = 0;
  private drehung = 0;
  private basisSkala = 0.28;
  private helligkeit = 1;
  private wach = 1;
  private zustand: OrbStateName = "idle";
  private denk = 0;
  private sprech = 0;
  private hoer = 0;
  private stimme = 0;
  private stimmeGlatt = 0;
  private blitz = 0;
  private reizRest = 0;
  private gefuehl: OrbEmotionName | null = null;
  private gefuehlRest = 0;
  private waerme = 0;
  private professor = false;
  private fortschritt: number | null = null;
  private zeigerZiel = new THREE.Vector2(0, 0);
  private zeiger = new THREE.Vector2(0, 0);
  private readonly wuerfel = zufall(20261128);
  private sichtbareStraenge: number;

  constructor(options?: { tempo?: number; helligkeit?: number }, pixelRatio = 1) {
    this.grundTempo = options?.tempo ?? 1.0;
    this.grundHelligkeit = 0.85 + 0.15 * (options?.helligkeit ?? 1.0);
    this.pixel = pixelRatio;
    this.sichtbareStraenge = this.straenge;
    this.group = new THREE.Group();
    this.groundGroup = new THREE.Group();
    this.group.add(this.netz);

    // --- Knoten: aeussere Huelle und innere Lage ---------------------------
    const z = this.wuerfel;
    const aussen = fibonacciKugel(42);
    const innen = fibonacciKugel(14);
    this.aussen = aussen.length;
    const farben = [CYAN, VIOLETT, ROSA, BLAU, VIOLETT, CYAN];
    for (const [liste, radius] of [[aussen, 0.85], [innen, 0.42]] as const) {
      for (const richtung of liste) {
        richtung.applyAxisAngle(new THREE.Vector3(0.3, 1, 0.2).normalize(), z() * 0.6);
        this.knoten.push({
          richtung: richtung.clone(),
          radius: radius * (0.9 + 0.2 * z()),
          takt: 0.35 + z() * 0.7,
          phase: z() * Math.PI * 2,
          wander: new THREE.Vector3(z() - 0.5, z() - 0.5, z() - 0.5).multiplyScalar(0.5),
          farbe: farben[Math.floor(z() * farben.length)].clone(),
          groesse: radius > 0.6 ? 0.17 + z() * 0.12 : 0.12 + z() * 0.07,
          feuer: 0,
        });
        this.lagen.push(new THREE.Vector3());
      }
    }
    // Moegliche Verbindungen: Nachbarn auf der Huelle, innen zu aussen, innen untereinander.
    const n = this.knoten.length;
    for (let a = 0; a < n; a++) {
      for (let b = a + 1; b < n; b++) {
        const beideAussen = a < this.aussen && b < this.aussen;
        const beideInnen = a >= this.aussen && b >= this.aussen;
        this.paare.push([a, b, beideAussen ? 0.62 : beideInnen ? 0.42 : 0.56]);
      }
    }

    this.punktGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    this.punktGeo.setAttribute("aFarbe", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    this.punktGeo.setAttribute("aGroesse", new THREE.BufferAttribute(new Float32Array(n), 1));
    this.punktMat = this.punktMaterial();
    this.punkte = new THREE.Points(this.punktGeo, this.punktMat);
    // Die Fensterhoehe in Pixeln fuer die Punktgroesse - direkt vor dem Zeichnen.
    const groesse = new THREE.Vector2();
    this.punkte.onBeforeRender = (r) => {
      r.getDrawingBufferSize(groesse);
      this.punktMat.uniforms.uHoehe.value = groesse.y;
    };

    this.linienGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(this.paare.length * 6), 3));
    this.linienGeo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(this.paare.length * 6), 3));
    this.linien = new THREE.LineSegments(this.linienGeo, this.linienMaterial(1.0));

    // --- Der Kern ------------------------------------------------------------
    this.kernGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array([0, 0, 0, 0, 0, 0]), 3));
    this.kernGeo.setAttribute("aFarbe", new THREE.BufferAttribute(new Float32Array([0.75, 0.95, 1.0, 0.35, 0.55, 1.0]), 3));
    this.kernGeo.setAttribute("aGroesse", new THREE.BufferAttribute(new Float32Array([0.45, 1.8]), 1));
    this.kern = new THREE.Points(this.kernGeo, this.punktMat);

    this.netz.add(this.linien, this.punkte, this.kern);

    // --- Lichtstraenge -------------------------------------------------------
    for (let i = 0; i < this.straenge; i++) {
      const seite = i % 2 === 0 ? 1 : -1;
      this.strangDaten.push({
        versatz: (z() - 0.5) * 0.9,
        tiefe: (z() - 0.5) * 0.6,
        phase: z() * Math.PI * 2,
        phase2: z() * Math.PI * 2,
        seite,
        farbe: (z() < 0.55 ? BLAU : z() < 0.6 ? VIOLETT : CYAN).clone(),
      });
    }
    const teile = this.straenge * (this.strangTeile - 1) * 2;
    this.strangGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(teile * 3), 3));
    this.strangGeo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(teile * 3), 3));
    this.strangLinien = new THREE.LineSegments(this.strangGeo, this.linienMaterial(1.0));
    this.group.add(this.strangLinien);

    for (let i = 0; i < this.funken; i++) {
      this.funkenDaten.push({ strang: Math.floor(z() * this.straenge), x: (z() - 0.5) * 4.8, tempo: 0.15 + z() * 0.35 });
    }
    this.funkenGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(this.funken * 3), 3));
    this.funkenGeo.setAttribute("aFarbe", new THREE.BufferAttribute(new Float32Array(this.funken * 3), 3));
    this.funkenGeo.setAttribute("aGroesse", new THREE.BufferAttribute(new Float32Array(this.funken), 1));
    this.funkenPunkte = new THREE.Points(this.funkenGeo, this.punktMat);
    this.group.add(this.funkenPunkte);

    for (let i = 0; i < this.dreiecke; i++) {
      this.dreieckDaten.push({
        strang: Math.floor(z() * this.straenge),
        x: (z() < 0.5 ? -1 : 1) * (1.1 + z() * 1.2),
        tempo: 0.05 + z() * 0.08,
        groesse: 0.08 + z() * 0.1,
        drehung: z() * Math.PI * 2,
        spin: (z() - 0.5) * 0.8,
      });
    }
    this.dreieckGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(this.dreiecke * 18), 3));
    this.dreieckGeo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(this.dreiecke * 18), 3));
    this.dreieckLinien = new THREE.LineSegments(this.dreieckGeo, this.linienMaterial(1.0));
    this.group.add(this.dreieckLinien);
  }

  private punktMaterial(): THREE.ShaderMaterial {
    const material = new THREE.ShaderMaterial({
      uniforms: { uSkala: { value: this.basisSkala }, uHoehe: { value: 600 } },
      vertexShader: PUNKT_VERTEX,
      fragmentShader: PUNKT_FRAGMENT,
      transparent: true,
      depthWrite: false,
      depthTest: false,
      blending: THREE.AdditiveBlending,
    });
    this.materialien.push(material);
    return material;
  }

  private linienMaterial(deckkraft: number): THREE.LineBasicMaterial {
    const material = new THREE.LineBasicMaterial({
      vertexColors: true,
      transparent: true,
      opacity: deckkraft,
      depthWrite: false,
      depthTest: false,
      blending: THREE.AdditiveBlending,
    });
    this.materialien.push(material);
    return material;
  }

  /** Hoehe eines Lichtstrangs an der Stelle x - eng im Kern, weit draussen. */
  private strangPunkt(i: number, x: number, t: number, ziel: THREE.Vector3): THREE.Vector3 {
    const d = this.strangDaten[i];
    const weite = 0.12 + 0.88 * THREE.MathUtils.smoothstep(Math.abs(x), 0.4, 2.1);
    const welle = 0.16 * Math.sin(x * 1.5 + t * 0.55 + d.phase) + 0.07 * Math.sin(x * 3.2 - t * 0.9 + d.phase2);
    const wogen = 1 + 0.6 * this.stimmeGlatt + 0.3 * this.hoer;
    const y = (d.versatz * 0.75 + welle * wogen) * weite;
    const zz = (d.tiefe + 0.1 * Math.cos(x * 1.1 + t * 0.4 + d.phase2)) * weite;
    return ziel.set(x, y, zz);
  }

  public setBaseScale(scale: number): void {
    this.basisSkala = scale;
    this.group.scale.setScalar(scale);
    this.groundGroup.scale.setScalar(scale);
    // Die Punktgroesse soll mit dem Orb wachsen, nicht nur der Abstand der Punkte.
    this.punktMat.uniforms.uSkala.value = scale;
  }

  public setVoiceLevel(level: number): void {
    if (Number.isFinite(level)) this.stimme = Math.min(1, Math.sqrt(Math.max(0, level) / 0.25));
  }

  public setFloatHeight(y: number): void {
    void y;
  }

  public setPointer(x: number, y: number, active: boolean): void {
    if (!active) {
      this.zeigerZiel.set(0, 0);
      return;
    }
    this.zeigerZiel.set(Math.max(-1.4, Math.min(1.4, x)), Math.max(-1.4, Math.min(1.4, y)));
  }

  public setState(state: OrbStateName): void {
    this.zustand = state;
  }

  public setProfessorMode(active: boolean): void {
    this.professor = active;
  }

  public setEmotion(emotion: OrbEmotionName | null, seconds = 2.4): void {
    this.gefuehl = emotion;
    this.gefuehlRest = emotion === null ? 0 : Math.max(0, seconds);
  }

  public react(kind: "click" | "surprise"): void {
    this.flash(kind === "surprise" ? 0.8 : 0.4);
    this.reizRest = kind === "surprise" ? 1.4 : 0.7;
    // Ein Klick laesst ein paar Knoten gleichzeitig feuern.
    for (let i = 0; i < 6; i++) this.knoten[Math.floor(this.wuerfel() * this.knoten.length)].feuer = 1;
  }

  public setVisualStyle(style: OrbVisualStyle): void {
    void style;
  }

  public flash(strength = 1.0): void {
    this.blitz = Math.max(this.blitz, Math.max(0, Math.min(1.2, strength)));
  }

  public setProgress(progress: number | null, indeterminate = false): void {
    this.fortschritt = progress;
    void indeterminate;
  }

  public get scaleFactor(): number {
    return this.basisSkala;
  }

  public applyAppearance(a: StateAppearance): void {
    this.helligkeit = this.grundHelligkeit * (0.85 + 0.2 * a.lightIntensity);
    this.wach = this.zustand === "offline" || this.zustand === "sleep" ? 0.4 : 1.0;
  }

  public update(elapsed: number, delta: number, a: StateAppearance): void {
    void elapsed;
    const schritt = Math.min(0.1, Math.max(0, delta));
    if (this.gefuehlRest > 0) {
      this.gefuehlRest = Math.max(0, this.gefuehlRest - schritt);
      if (this.gefuehlRest === 0) this.gefuehl = null;
    }
    this.reizRest = Math.max(0, this.reizRest - schritt * 1.6);
    this.blitz = Math.max(0, this.blitz - schritt * 2.2);

    const denkt = this.zustand === "thinking" || this.zustand === "busy" || this.fortschritt !== null;
    const spricht = this.zustand === "speaking";
    const hoert = this.zustand === "listening";
    this.denk += ((denkt ? 1 : 0) - this.denk) * Math.min(1, schritt * 2.5);
    this.sprech += ((spricht ? 1 : 0) - this.sprech) * Math.min(1, schritt * 4);
    this.hoer += ((hoert ? 1 : 0) - this.hoer) * Math.min(1, schritt * 3);
    const ziel = spricht ? this.stimme : 0;
    this.stimmeGlatt += (ziel - this.stimmeGlatt) * Math.min(1, schritt * (ziel > this.stimmeGlatt ? 18 : 7));
    const waermeZiel = this.professor ? -0.2 : GEFUEHL_WAERME[this.gefuehl ?? ""] ?? 0;
    this.waerme += (waermeZiel - this.waerme) * Math.min(1, schritt * 2);

    const tempo =
      this.grundTempo * Math.max(0.3, a.speed) *
      (1 + 0.6 * this.hoer + 0.4 * this.denk + 1.4 * this.stimmeGlatt + this.reizRest * 0.5);
    this.eigenzeit += schritt * tempo;
    this.drehung += schritt * (0.12 + 0.55 * this.denk + 0.2 * this.stimmeGlatt);
    const t = this.eigenzeit;
    const licht = this.helligkeit * this.wach * (1 + 0.6 * this.blitz);

    // --- Knoten bewegen und feuern lassen -------------------------------------
    const feuerRate = 0.25 + 1.8 * this.denk + 2.5 * this.stimmeGlatt + 0.8 * this.hoer;
    const atmen = 1 + 0.035 * Math.sin(t * 0.9) + 0.06 * this.hoer + 0.16 * this.stimmeGlatt;
    const pos = this.punktGeo.getAttribute("position") as THREE.BufferAttribute;
    const farb = this.punktGeo.getAttribute("aFarbe") as THREE.BufferAttribute;
    const gross = this.punktGeo.getAttribute("aGroesse") as THREE.BufferAttribute;
    const tmp = new THREE.Vector3();
    const warm = new THREE.Color();
    for (let i = 0; i < this.knoten.length; i++) {
      const k = this.knoten[i];
      if (this.wuerfel() < feuerRate * schritt * 0.18) k.feuer = 1;
      k.feuer = Math.max(0, k.feuer - schritt * 1.8);
      // Wandern: die Richtung pendelt um ihre Ruhelage, der Abstand atmet.
      tmp.copy(k.richtung)
        .addScaledVector(k.wander, Math.sin(t * k.takt + k.phase))
        .add(new THREE.Vector3(
          0.12 * Math.sin(t * 0.7 * k.takt + k.phase * 1.3),
          0.12 * Math.cos(t * 0.6 * k.takt + k.phase),
          0.12 * Math.sin(t * 0.5 * k.takt + k.phase * 0.7),
        ))
        .normalize();
      const r = k.radius * atmen * (1 + 0.07 * Math.sin(t * k.takt * 1.7 + k.phase) + 0.05 * k.feuer);
      this.lagen[i].copy(tmp).multiplyScalar(r);
      pos.setXYZ(i, this.lagen[i].x, this.lagen[i].y, this.lagen[i].z);
      const funkeln = 0.75 + 0.25 * Math.sin(t * 2.3 * k.takt + k.phase);
      const staerke = licht * (funkeln + 1.4 * k.feuer + 0.3 * this.hoer);
      warm.copy(k.farbe).lerp(ROSA, Math.max(0, this.waerme)).lerp(CYAN, Math.max(0, -this.waerme));
      farb.setXYZ(i, warm.r * staerke, warm.g * staerke, warm.b * staerke);
      gross.setX(i, k.groesse * (1 + 0.8 * k.feuer + 0.25 * this.stimmeGlatt));
    }
    pos.needsUpdate = true;
    farb.needsUpdate = true;
    gross.needsUpdate = true;

    // --- Verbindungen: entstehen und loesen sich -------------------------------
    const lpos = this.linienGeo.getAttribute("position") as THREE.BufferAttribute;
    const lfarb = this.linienGeo.getAttribute("color") as THREE.BufferAttribute;
    const reichweite = 1 + 0.25 * this.denk + 0.15 * this.stimmeGlatt;
    for (let p = 0; p < this.paare.length; p++) {
      const [ia, ib, grenze] = this.paare[p];
      const pa = this.lagen[ia];
      const pb = this.lagen[ib];
      const d = pa.distanceTo(pb);
      const g = grenze * reichweite;
      // Weich ein- und ausblenden statt hartem An/Aus.
      const sicht = 1 - THREE.MathUtils.smoothstep(d, g * 0.7, g);
      const ka = this.knoten[ia];
      const kb = this.knoten[ib];
      const s = sicht * licht * (0.5 + 0.9 * Math.max(ka.feuer, kb.feuer) + 0.2 * this.sprech);
      lpos.setXYZ(p * 2, pa.x, pa.y, pa.z);
      lpos.setXYZ(p * 2 + 1, pb.x, pb.y, pb.z);
      lfarb.setXYZ(p * 2, ka.farbe.r * s, ka.farbe.g * s, ka.farbe.b * s);
      lfarb.setXYZ(p * 2 + 1, kb.farbe.r * s, kb.farbe.g * s, kb.farbe.b * s);
    }
    lpos.needsUpdate = true;
    lfarb.needsUpdate = true;

    // --- Kern ------------------------------------------------------------------
    const kernGross = this.kernGeo.getAttribute("aGroesse") as THREE.BufferAttribute;
    const kernFarb = this.kernGeo.getAttribute("aFarbe") as THREE.BufferAttribute;
    const puls = 1 + 0.08 * Math.sin(t * 1.6) + 0.7 * this.stimmeGlatt + 0.25 * this.denk * Math.sin(t * 5);
    kernGross.setX(0, 0.45 * puls);
    kernGross.setX(1, 1.8 * (0.9 + 0.45 * this.stimmeGlatt + 0.15 * this.hoer));
    const kl = licht * (1 + 0.5 * this.stimmeGlatt);
    kernFarb.setXYZ(0, 0.75 * kl, 0.95 * kl, 1.0 * kl);
    kernFarb.setXYZ(1, 0.16 * kl, 0.24 * kl, 0.7 * kl);
    kernGross.needsUpdate = true;
    kernFarb.needsUpdate = true;

    // --- Lichtstraenge ---------------------------------------------------------
    const spos = this.strangGeo.getAttribute("position") as THREE.BufferAttribute;
    const sfarb = this.strangGeo.getAttribute("color") as THREE.BufferAttribute;
    const a1 = new THREE.Vector3();
    const a2 = new THREE.Vector3();
    let j = 0;
    const breite = 2.5;
    for (let i = 0; i < this.straenge; i++) {
      const d = this.strangDaten[i];
      const zeigen = i < this.sichtbareStraenge ? 1 : 0;
      for (let s = 0; s < this.strangTeile - 1; s++) {
        const x1 = -breite + (2 * breite * s) / (this.strangTeile - 1);
        const x2 = -breite + (2 * breite * (s + 1)) / (this.strangTeile - 1);
        this.strangPunkt(i, x1, t, a1);
        this.strangPunkt(i, x2, t, a2);
        // Aussen ausblenden, im Kern gedaempft - so scheinen sie hindurchzufliessen.
        const mitte = (Math.abs(x1) + Math.abs(x2)) / 2;
        const rand = 1 - THREE.MathUtils.smoothstep(mitte, 1.7, breite);
        const kernNaehe = 0.35 + 0.65 * THREE.MathUtils.smoothstep(mitte, 0.15, 0.7);
        const fluss = 0.7 + 0.3 * Math.sin(mitte * 4 - t * 2.2 * d.seite + d.phase);
        const st = zeigen * rand * kernNaehe * fluss * licht * (0.3 + 0.25 * this.hoer + 0.3 * this.stimmeGlatt);
        spos.setXYZ(j, a1.x, a1.y, a1.z);
        spos.setXYZ(j + 1, a2.x, a2.y, a2.z);
        sfarb.setXYZ(j, d.farbe.r * st, d.farbe.g * st, d.farbe.b * st);
        sfarb.setXYZ(j + 1, d.farbe.r * st, d.farbe.g * st, d.farbe.b * st);
        j += 2;
      }
    }
    spos.needsUpdate = true;
    sfarb.needsUpdate = true;

    // Funken treiben vom Kern nach aussen die Straenge entlang.
    const fpos = this.funkenGeo.getAttribute("position") as THREE.BufferAttribute;
    const ffarb = this.funkenGeo.getAttribute("aFarbe") as THREE.BufferAttribute;
    const fgross = this.funkenGeo.getAttribute("aGroesse") as THREE.BufferAttribute;
    for (let i = 0; i < this.funken; i++) {
      const f = this.funkenDaten[i];
      const richtung = f.x >= 0 ? 1 : -1;
      f.x += richtung * schritt * f.tempo * (1 + 1.5 * this.stimmeGlatt + 0.6 * this.hoer);
      if (Math.abs(f.x) > breite) {
        f.x = (this.wuerfel() < 0.5 ? -1 : 1) * (0.3 + this.wuerfel() * 0.3);
        f.strang = Math.floor(this.wuerfel() * this.sichtbareStraenge);
      }
      this.strangPunkt(f.strang, f.x, t, a1);
      fpos.setXYZ(i, a1.x, a1.y, a1.z);
      const rand = 1 - THREE.MathUtils.smoothstep(Math.abs(f.x), 1.8, breite);
      const st = rand * licht * (0.6 + 0.4 * Math.sin(t * 3 + i));
      const c = i % 3 === 0 ? CYAN : i % 3 === 1 ? ROSA : BLAU;
      ffarb.setXYZ(i, c.r * st, c.g * st, c.b * st);
      fgross.setX(i, 0.07 + (i % 4) * 0.025);
    }
    fpos.needsUpdate = true;
    ffarb.needsUpdate = true;
    fgross.needsUpdate = true;

    // Kleine Dreiecke treiben langsam an den Straengen und drehen sich.
    const dpos = this.dreieckGeo.getAttribute("position") as THREE.BufferAttribute;
    const dfarb = this.dreieckGeo.getAttribute("color") as THREE.BufferAttribute;
    const ecke = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
    for (let i = 0; i < this.dreiecke; i++) {
      const dr = this.dreieckDaten[i];
      dr.x += Math.sign(dr.x || 1) * schritt * dr.tempo;
      dr.drehung += schritt * dr.spin;
      if (Math.abs(dr.x) > breite) {
        dr.x = Math.sign(dr.x) * 1.0;
        dr.strang = Math.floor(this.wuerfel() * this.sichtbareStraenge);
      }
      this.strangPunkt(dr.strang, dr.x, t, a1);
      for (let e = 0; e < 3; e++) {
        const w = dr.drehung + (e * Math.PI * 2) / 3;
        ecke[e].set(a1.x + Math.cos(w) * dr.groesse, a1.y + Math.sin(w) * dr.groesse * 0.8, a1.z + Math.sin(w * 0.7) * dr.groesse * 0.5);
      }
      const rand = 1 - THREE.MathUtils.smoothstep(Math.abs(dr.x), 1.9, breite);
      const st = rand * licht * 0.45;
      for (let e = 0; e < 3; e++) {
        const p1 = ecke[e];
        const p2 = ecke[(e + 1) % 3];
        const b = i * 6 + e * 2;
        dpos.setXYZ(b, p1.x, p1.y, p1.z);
        dpos.setXYZ(b + 1, p2.x, p2.y, p2.z);
        dfarb.setXYZ(b, CYAN.r * st, CYAN.g * st, CYAN.b * st);
        dfarb.setXYZ(b + 1, VIOLETT.r * st, VIOLETT.g * st, VIOLETT.b * st);
      }
    }
    dpos.needsUpdate = true;
    dfarb.needsUpdate = true;

    // Drehen, leichtes Taumeln, dem Zeiger folgen.
    this.netz.rotation.y = this.drehung;
    this.netz.rotation.x = 0.25 * Math.sin(t * 0.21);
    this.netz.rotation.z = 0.12 * Math.sin(t * 0.17);
    const folgen = 1 - Math.exp(-schritt * 6.0);
    this.zeiger.lerp(this.zeigerZiel, folgen);
    this.group.rotation.y = this.zeiger.x * 0.15;
    this.group.rotation.x = -this.zeiger.y * 0.1;
  }

  public setQuality(level: number): void {
    const stufe = Math.max(0, Math.min(2, Math.round(level)));
    this.sichtbareStraenge = stufe === 0 ? 12 : stufe === 1 ? 20 : this.straenge;
  }

  public dispose(): void {
    for (const geo of [this.punktGeo, this.linienGeo, this.kernGeo, this.strangGeo, this.funkenGeo, this.dreieckGeo]) {
      geo.dispose();
    }
    for (const m of this.materialien) m.dispose();
    this.group.clear();
    this.groundGroup.clear();
  }
}
