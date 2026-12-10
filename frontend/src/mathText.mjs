const superscriptDigits = { '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '+': '⁺', '-': '⁻' };
Object.assign(superscriptDigits, { a: 'ᵃ', b: 'ᵇ', c: 'ᶜ', d: 'ᵈ', e: 'ᵉ', f: 'ᶠ', g: 'ᵍ', h: 'ʰ', i: 'ⁱ', j: 'ʲ', k: 'ᵏ', l: 'ˡ', m: 'ᵐ', n: 'ⁿ', o: 'ᵒ', p: 'ᵖ', r: 'ʳ', s: 'ˢ', t: 'ᵗ', u: 'ᵘ', v: 'ᵛ', w: 'ʷ', x: 'ˣ', y: 'ʸ', z: 'ᶻ' });
const subscriptDigits = { '0': '₀', '1': '₁', '2': '₂', '3': '₃', '4': '₄', '5': '₅', '6': '₆', '7': '₇', '8': '₈', '9': '₉', '+': '₊', '-': '₋' };

export function formatMathText(value) {
  return String(value ?? '')
    .replace(/\\\r?\n/g, '\n')
    .replace(/```(?:math|latex)\s*([\s\S]*?)```/gi, '$1')
    .replace(/\\\*\*/g, '**')
    .replace(/\\_/g, '_')
    .replace(/\\([*_])/g, '$1')
    .replace(/\*\*([\s\S]+?)\*\*/g, '$1')
    .replace(/(^|\n)\s*[-*]\s+/g, '$1• ')
    .replace(/(^|\n)\s*\\[-*]\s+/g, '$1• ')
    .replace(/\\\(/g, '').replace(/\\\)/g, '')
    .replace(/\\\[/g, '').replace(/\\\]/g, '')
    .replace(/\$\$([\s\S]*?)\$\$/g, '$1')
    .replace(/\$([^$\n]+)\$/g, '$1')
    .replace(/\\(?:left|right)\b/g, '')
    .replace(/\\(?:,|;|!|quad|qquad)\s*/g, ' ')
    .replace(/\\lim\s*_\s*\{\s*([^{}]*?)\s*\\to\s*([^{}]+?)\s*\}/g, 'lim($1→$2) ')
    .replace(/\\int\s*_\s*\{?([^{}_^\s]+)\}?\s*\^\s*\{?([^{}\s]+)\}?/g, '∫(from $1 to $2) ')
    .replace(/\\(?:dfrac|tfrac|frac)\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, '($1)/($2)')
    .replace(/\\sqrt\s*\{([^{}]*)\}/g, '√($1)')
    .replace(/\\text\s*\{([^{}]*)\}/g, '$1')
    .replace(/\\(?:cdot|times|div|pm|mp|leq?|geq?|neq|approx|infty|to|rightarrow|leftarrow|pi|theta|alpha|beta|gamma|Delta|sum|prod|sin|cos|tan|cot|ln|log|exp|partial|nabla|int)\b/g, command => ({
      '\\cdot': '·', '\\times': '×', '\\div': '÷', '\\pm': '±', '\\mp': '∓',
      '\\le': '≤', '\\leq': '≤', '\\ge': '≥', '\\geq': '≥', '\\neq': '≠',
      '\\approx': '≈', '\\infty': '∞', '\\to': '→', '\\rightarrow': '→',
      '\\leftarrow': '←', '\\pi': 'π', '\\theta': 'θ', '\\alpha': 'α',
      '\\beta': 'β', '\\gamma': 'γ', '\\Delta': 'Δ', '\\sum': 'Σ',
      '\\prod': 'Π', '\\sin': 'sin', '\\cos': 'cos', '\\tan': 'tan',
      '\\cot': 'cot', '\\ln': 'ln', '\\log': 'log', '\\exp': 'exp',
      '\\partial': '∂', '\\nabla': '∇', '\\int': '∫',
    })[command] || command)
    .replace(/([\p{L}\d)])\s*\^\s*\{?([\p{L}\d+-]+)\}?/gu, (_, base, exponent) => base + [...exponent].map(char => superscriptDigits[char] || char).join(''))
    .replace(/([\p{L}\d)])\s*_\s*\{?(\d+)\}?/gu, (_, base, index) => base + [...index].map(char => subscriptDigits[char] || char).join(''))
    .replace(/[{}]/g, '')
    .replace(/\\([#$%&])/g, '$1')
    .replace(/[ \t]+/g, ' ');
}
