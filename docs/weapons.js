/* Original line-art weapon blueprints (hand-drawn SVG, not game assets). Stroke = currentColor. */
const WEAPONS = {
  rifle: `<svg viewBox="0 0 320 110" class="wpn" aria-hidden="true">
    <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
      <path d="M14 46 L66 40 L70 41 L70 58 L64 60 L18 72 Q10 73 10 66 L10 52 Q10 47 14 46 Z"/>
      <path d="M26 50 L58 46 M24 62 L56 55" opacity=".45"/>
      <path d="M70 38 L158 36 L160 40 L160 56 L70 58 Z"/>
      <path d="M78 36 L80 31 L92 31 L94 36"/>
      <path d="M104 57 L114 57 L110 84 Q109 88 104 88 L97 88 Q93 88 94 84 Z"/>
      <path d="M108 57 Q112 66 104 70 Q98 71 97 66"/>
      <path d="M126 56 L144 56 Q146 72 140 86 Q138 92 132 96 L122 94 Q130 82 128 70 Z"/>
      <path d="M131 60 Q134 74 128 88" opacity=".45"/>
      <path d="M160 40 L214 40 L214 54 L160 54"/>
      <path d="M168 44 L206 44 M168 50 L206 50" opacity=".45"/>
      <path d="M160 33 L236 33 L236 37 L160 37"/>
      <path d="M214 44 L284 44 L284 49 L214 49"/>
      <path d="M236 44 L236 28 L242 28 L244 44"/>
      <path d="M284 41 L298 41 L298 52 L284 52 Z"/>
      <path d="M298 44 L304 44 M298 49 L304 49" opacity=".6"/>
    </g></svg>`,
  rifle_ct: `<svg viewBox="0 0 320 110" class="wpn" aria-hidden="true">
    <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
      <path d="M12 44 L40 42 L40 64 L12 66 Q8 66 8 62 L8 48 Q8 44 12 44 Z"/>
      <path d="M40 46 L70 45 L70 57 L40 60"/>
      <path d="M70 36 L162 36 L162 56 L70 58 Z"/>
      <path d="M84 36 L84 26 L150 26 L150 36"/>
      <path d="M90 26 L90 21 L144 21 L144 26" opacity=".55"/>
      <path d="M100 57 L111 57 L106 86 Q105 90 100 90 L94 90 Q90 90 91 86 Z"/>
      <path d="M122 56 L140 56 L138 96 L124 96 Z"/>
      <path d="M124 64 L138 64 M124 72 L138 72 M124 80 L138 80" opacity=".4"/>
      <path d="M162 38 L222 38 L222 55 L162 55 Z"/>
      <path d="M170 42 L170 51 M180 42 L180 51 M190 42 L190 51 M200 42 L200 51 M210 42 L210 51" opacity=".4"/>
      <path d="M222 44 L300 44 L300 49 L222 49"/>
      <path d="M236 44 L238 30 L244 30 L246 44"/>
      <path d="M262 41 L300 41 L300 52 L262 52" opacity=".55"/>
    </g></svg>`,
  sniper: `<svg viewBox="0 0 320 110" class="wpn" aria-hidden="true">
    <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
      <path d="M8 50 L36 46 Q44 45 50 48 L88 50 L90 64 L60 64 Q52 76 40 78 L12 80 Q6 80 6 74 L6 56 Q6 51 8 50 Z"/>
      <path d="M44 56 Q52 54 58 58 Q56 66 48 66 Q42 64 44 56 Z" opacity=".7"/>
      <path d="M22 46 L22 40 L44 38 L46 45" opacity=".6"/>
      <path d="M88 48 L170 47 L170 60 L88 62"/>
      <path d="M104 62 L114 62 L108 86 Q107 90 102 89 L97 88 Q94 87 95 84 Z"/>
      <path d="M116 62 Q122 74 112 76" />
      <path d="M140 60 L156 60 L156 76 L140 76 Z"/>
      <path d="M150 47 L154 40 L160 40" />
      <circle cx="162" cy="40" r="3"/>
      <path d="M92 24 L102 24 L108 28 L156 28 L162 24 L176 24 L176 38 L162 38 L156 34 L108 34 L102 38 L92 38 Z"/>
      <path d="M126 28 L126 22 L138 22 L138 28 M126 40 L126 34 M138 40 L138 34" opacity=".7"/>
      <path d="M118 38 L118 47 M146 38 L146 47"/>
      <path d="M170 50 L220 50 L220 58 L170 58"/>
      <path d="M220 51 L292 51 L292 56 L220 56"/>
      <path d="M292 49 L306 49 L306 58 L292 58 Z"/>
      <path d="M210 58 L198 90 M214 58 L226 90" opacity=".55"/>
    </g></svg>`,
  flash: `<svg viewBox="0 0 320 110" class="wpn" aria-hidden="true">
    <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
      <rect x="128" y="34" width="44" height="66" rx="6"/>
      <path d="M128 46 L172 46 M128 88 L172 88" opacity=".55"/>
      <path d="M134 52 L134 82 M142 52 L142 82 M150 52 L150 82 M158 52 L158 82 M166 52 L166 82" opacity=".35"/>
      <rect x="140" y="24" width="20" height="10" rx="2"/>
      <path d="M160 26 L184 30 L188 64 Q189 70 184 70" />
      <circle cx="132" cy="22" r="7"/>
      <path d="M139 22 L146 26"/>
      <path d="M196 30 L214 22 M200 44 L222 44 M196 58 L214 66" opacity=".5"/>
      <path d="M104 30 L86 22 M100 44 L78 44 M104 58 L86 66" opacity=".5"/>
    </g></svg>`,
  pistol: `<svg viewBox="0 0 320 110" class="wpn" aria-hidden="true">
    <g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">
      <path d="M84 36 L176 36 L178 40 L178 52 L84 52 Q80 52 80 48 L80 40 Q80 36 84 36 Z"/>
      <path d="M90 40 L90 48 M96 40 L96 48 M102 40 L102 48" opacity=".45"/>
      <path d="M86 36 L88 31 L94 31 L95 36 M168 36 L169 32 L173 32 L174 36"/>
      <path d="M86 52 L132 52 L132 58 L96 60"/>
      <path d="M96 58 L112 58 L104 92 Q103 96 98 96 L86 96 Q81 96 82 91 Z"/>
      <path d="M92 66 L104 66 M90 74 L102 74 M88 82 L100 82" opacity=".35"/>
      <path d="M112 58 Q124 72 112 74 L108 72"/>
      <path d="M178 40 L250 40 L250 50 L178 50" />
      <path d="M190 40 L190 50 M210 40 L210 50 M230 40 L230 50" opacity=".4"/>
      <path d="M250 42 L256 42 L256 48 L250 48"/>
    </g></svg>`
};
