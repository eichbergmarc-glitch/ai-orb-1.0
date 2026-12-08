/**
 * Utility-Funktionen für mathematische Operationen in der Orb-Animation.
 *
 * Diese Funktionen werden von mehreren Renderers verwendet und sind hier
 * zentralisiert, um Code-Duplikation zu vermeiden.
 */

/**
 * Pseudo-Zufallszahlengenerator mit Seed - die Vorlage aller Orb-Animationen.
 *
 * Verwendet das \"Random Float\" Verfahren von Paul Bourke. Gibt bei gleicher
 * Seed immer die gleiche Sequenz zurück - das braucht man für Animationen,
 * die auf dem Server und Client synchron laufen sollen.
 *
 * @param saat Die Seed-Zahl (Integer) - gleiche Seed = gleiche Sequenz
 * @returns Eine Funktion, die bei jedem Aufruf die nächste Zufallszahl gibt
 */
export function zufall(saat: number): () => number {
  let zustand = saat % 2147483647;
  if (zustand <= 0) zustand += 2147483646;

  return (): number => {
    zustand = (zustand * 16807) % 2147483647;
    return (zustand - 1) / 2147483646;
  };
}

/**
 * Clamp: Begrenzt einen Wert auf einen Bereich.
 *
 * @param value Der Eingabewert
 * @param low Die untere Grenze
 * @param high Die obere Grenze
 * @returns Der begrenzte Wert
 */
export function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value));
}

/**
 * Lineare Interpolation zwischen zwei Werten.
 *
 * @param a Startwert
 * @param b Endwert
 * @param t Interpolationsfaktor (0...1)
 * @returns Der interpolierte Wert
 */
export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

/**
 * Smooth Step - sanfte Interpolation mit beschleunigter Zu- und Abnahme.
 *
 * @param t Eingabe (0...1)
 * @returns Der geglättete Wert (0...1)
 */
export function smoothstep(t: number): number {
  const tt = clamp(t, 0, 1);
  return tt * tt * (3 - 2 * tt);
}

/**
 * Weiche Minimum-Funktion für sanfte Übergänge zwischen Formen.
 *
 * @param a Erster Wert
 * @param b Zweiter Wert
 * @param k Weichheitsparameter
 * @returns Sanftes Minimum
 */
export function smoothMin(a: number, b: number, k: number): number {
  const h = Math.min(1, Math.max(0, 0.5 + (0.5 * (b - a)) / k));
  return b * (1 - h) + a * h - k * h * (1 - h);
}

/**
 * Weiche Maximum-Funktion für sanfte Aussparungen in Formen.
 *
 * @param a Erster Wert
 * @param b Zweiter Wert
 * @param k Weichheitsparameter
 * @returns Sanftes Maximum
 */
export function smoothMax(a: number, b: number, k: number): number {
  const h = Math.min(1, Math.max(0, 0.5 - (0.5 * (b - a)) / k));
  return b * (1 - h) + a * h + k * h * (1 - h);
}
