#include <lib/base/eerror.h>
#include <lib/gdi/egl/gles_version.h>
#include <lib/gdi/egl/shader/gadvanced_shader.h>

// ---------------------------------------------------------------------------
// GLES 3.0 shader sources
// ---------------------------------------------------------------------------
#if defined(HAVE_GLES3)
static const char* vertex_shader_es3 = R"(#version 300 es
    layout(location = 0) in vec2 position;
    uniform mat4 u_projection;
    out vec2 v_pos;
    void main() {
        gl_Position = u_projection * vec4(position, 0.0, 1.0);
        v_pos = position;
    }
)";

static const char* fragment_shader_es3 = R"(#version 300 es
)"
#ifdef DREAMNEXTGEN
	"#define DREAMNEXTGEN 1\n"
#endif
	R"(
    precision mediump float;

    in vec2 v_pos;
    out vec4 frag_color;

    uniform vec4 u_rect_size;
    uniform float u_radius;
    uniform int u_edges;
    uniform vec4 u_solid_color;
    uniform float u_border_width;
    uniform vec4 u_border_color;

    uniform int u_num_stops;
    uniform vec4 u_gradient_colors[16];
    uniform float u_gradient_stops[16];
    uniform int u_gradient_orientation;
    uniform int u_alphablend;
    uniform float u_gradient_full_size;
    uniform float u_hard_edge;
    uniform float u_hole_aa;

    float udRoundBox(vec2 p, vec2 b, float r) {
        vec2 d = abs(p) - b + vec2(r);
        return min(max(d.x, d.y), 0.0) + length(max(d, 0.0)) - r;
    }

    void main() {
        float coverage = 1.0;
        vec2 half_size = u_rect_size.zw * 0.5;
        vec2 center = vec2(u_rect_size.x, u_rect_size.y) + half_size;
        vec2 p = v_pos - center;
        float r = u_radius;

        if (u_radius > 0.0) {
            if (p.x < 0.0 && p.y < 0.0 && (u_edges & 1) == 0) r = 0.0;
            if (p.x > 0.0 && p.y < 0.0 && (u_edges & 2) == 0) r = 0.0;
            if (p.x < 0.0 && p.y > 0.0 && (u_edges & 4) == 0) r = 0.0;
            if (p.x > 0.0 && p.y > 0.0 && (u_edges & 8) == 0) r = 0.0;

            float dist = udRoundBox(p, half_size, r);
            // Analytic coverage ramp over ~1px instead of a hard discard at
            // dist>0.5 - the same technique Ganesh's round-rect ops use for
            // GPU antialiasing (see GrOvalOpFactory): udRoundBox's signed
            // distance is how many pixels outside the shape this fragment
            // is, so fading coverage to 0 across that last pixel replaces a
            // jagged binary edge with a soft one at the same per-pixel cost.
            coverage = clamp(0.5 - dist, 0.0, 1.0);
            if (u_hard_edge > 0.5) coverage = coverage >= 0.5 ? 1.0 : 0.0;
            if (coverage <= 0.0) discard;
        }

        vec4 final_color = u_solid_color;

        if (u_num_stops > 0) {
            float t = 0.0;
            if (u_gradient_orientation == 2) {
                float gradient_size = u_gradient_full_size > 0.0 ? u_gradient_full_size : u_rect_size.z;
                t = (v_pos.x - u_rect_size.x) / max(gradient_size - 1.0, 1.0);
            } else {
                float gradient_size = u_gradient_full_size > 0.0 ? u_gradient_full_size : u_rect_size.w;
                t = (v_pos.y - u_rect_size.y) / max(gradient_size - 1.0, 1.0);
            }

            vec4 grad_color = u_gradient_colors[0];
            for (int i = 0; i < 15; i++) {
                if (i >= u_num_stops - 1) break;
                if (t >= u_gradient_stops[i] && t <= u_gradient_stops[i+1]) {
                    float range = u_gradient_stops[i+1] - u_gradient_stops[i];
                    float f = (t - u_gradient_stops[i]) / range;
                    grad_color = mix(u_gradient_colors[i], u_gradient_colors[i+1], f);
                    break;
                }
            }

            // GLSL ES 1.00 (Appendix A) only allows constant-index-expressions
            // for uniform arrays in a fragment shader - u_num_stops - 1 is a
            // runtime uniform, which GLES drivers may reject. Find the last stop
            // with a loop index instead, which is a constant-index-expression.
            for (int i = 0; i < 16; i++) {
                if (i == u_num_stops - 1 && t > u_gradient_stops[i]) {
                    grad_color = u_gradient_colors[i];
                }
            }

            if (u_alphablend == 1) {
                final_color.rgb = mix(final_color.rgb, grad_color.rgb, grad_color.a);
            } else {
                final_color = grad_color;
            }
        }

        if (u_border_width > 0.0) {
            // Second, inset SDF for the fill/border split: a fragment inside
            // the shrunk-by-border_width rounded box is fill, one between it
            // and the outer edge (already established by `coverage` above)
            // is border - same analytic-ramp antialiasing as the outer edge,
            // just against this inner boundary instead.
            float inner_r = max(r - u_border_width, 0.0);
            vec2 inner_half = max(half_size - vec2(u_border_width), vec2(0.0));
            float inner_dist = udRoundBox(p, inner_half, inner_r);
            float inner_coverage = clamp(0.5 - inner_dist, 0.0, 1.0);
            final_color = mix(u_border_color, final_color, inner_coverage);
        }

        if (u_hole_aa > 0.5) {
            if (u_hole_aa > 1.5) final_color.rgb *= final_color.a;
            final_color.a = coverage;
        } else {
            final_color.a *= coverage;
        }

        // See gshader.cpp's fragment shader for why this swap is here -
        // same render-target-vs-scanout channel-order mismatch applies to
        // every solid-color/gradient draw with no texture to compensate via
        // GL_TEXTURE_SWIZZLE.
#ifdef DREAMNEXTGEN
        frag_color = final_color;
#else
        frag_color = final_color.bgra;
#endif
    }
)";
#endif

// ---------------------------------------------------------------------------
// GLES 2.0 shader sources
// Note: bitwise operators on int uniforms are NOT supported in GLSL ES 1.00.
// We replace the bitmask corner test with float comparisons using float uniforms.
// ---------------------------------------------------------------------------
static const char* vertex_shader_es2 = R"(#version 100
    attribute vec2 position;
    uniform mat4 u_projection;
    varying vec2 v_pos;
    void main() {
        gl_Position = u_projection * vec4(position, 0.0, 1.0);
        v_pos = position;
    }
)";

static const char* fragment_shader_es2 = R"(#version 100
)"
#ifdef DREAMNEXTGEN
	"#define DREAMNEXTGEN 1\n"
#endif
	R"(
#ifdef GL_FRAGMENT_PRECISION_HIGH
    precision highp float;
#else
    precision mediump float;
#endif

    varying vec2 v_pos;

    uniform vec4 u_rect_size;
    uniform float u_radius;
    // Per-corner radii replaces bitmask (GLSL ES 1.00 has no bitwise ops on int uniforms)
    uniform float u_r_tl; // top-left
    uniform float u_r_tr; // top-right
    uniform float u_r_bl; // bottom-left
    uniform float u_r_br; // bottom-right
    uniform float u_hard_edge;
    uniform float u_hole_aa;
    uniform int u_coverage_pass;
    uniform vec4 u_solid_color;
    uniform float u_border_width;
    uniform vec4 u_border_color;

    uniform int u_num_stops;
    uniform vec4 u_gradient_colors[16];
    uniform float u_gradient_stops[16];
    uniform int u_gradient_orientation;
    uniform int u_alphablend;
    uniform float u_gradient_full_size;

    float udRoundBox(vec2 p, vec2 b, float r) {
        vec2 d = abs(p) - b + vec2(r);
        return min(max(d.x, d.y), 0.0) + length(max(d, 0.0)) - r;
    }

    void main() {
        float coverage = 1.0;
        vec2 half_size = u_rect_size.zw * 0.5;
        vec2 center = vec2(u_rect_size.x, u_rect_size.y) + half_size;
        vec2 p = v_pos - center;
        float r = u_radius;

        if (u_radius > 0.0) {
            if (p.x < 0.0 && p.y < 0.0) r = u_r_tl;
            if (p.x > 0.0 && p.y < 0.0) r = u_r_tr;
            if (p.x < 0.0 && p.y > 0.0) r = u_r_bl;
            if (p.x > 0.0 && p.y > 0.0) r = u_r_br;

            float dist = udRoundBox(p, half_size, r);
            // See the ES3 fragment shader above for why this is a coverage
            // ramp instead of a hard discard.
            coverage = clamp(0.5 - dist, 0.0, 1.0);
            if (u_hard_edge > 0.5) coverage = coverage >= 0.5 ? 1.0 : 0.0;
            if (coverage <= 0.0) discard;
        }

        vec4 final_color = u_solid_color;

        if (u_num_stops > 0) {
            float t = 0.0;
            if (u_gradient_orientation == 2) {
                float gradient_size = u_gradient_full_size > 0.0 ? u_gradient_full_size : u_rect_size.z;
                t = (v_pos.x - u_rect_size.x) / max(gradient_size - 1.0, 1.0);
            } else {
                float gradient_size = u_gradient_full_size > 0.0 ? u_gradient_full_size : u_rect_size.w;
                t = (v_pos.y - u_rect_size.y) / max(gradient_size - 1.0, 1.0);
            }

            vec4 grad_color = u_gradient_colors[0];
            float prev_stop = u_gradient_stops[0];
            vec4 prev_color = u_gradient_colors[0];
            bool found = false;
            for (int i = 1; i < 16; i++) {
                if (i < u_num_stops && !found) {
                    float cur_stop = u_gradient_stops[i];
                    if (t >= prev_stop && t <= cur_stop) {
                        float f = (t - prev_stop) / max(cur_stop - prev_stop, 0.0001);
                        grad_color = mix(prev_color, u_gradient_colors[i], f);
                        found = true;
                    }
                    prev_stop = cur_stop;
                    prev_color = u_gradient_colors[i];
                }
            }

            // GLSL ES 1.00 (Appendix A) only allows constant-index-expressions
            // for uniform arrays in a fragment shader - u_num_stops - 1 is a
            // runtime uniform, which GLES drivers may reject. Find the last stop
            // with a loop index instead, which is a constant-index-expression.
            for (int i = 0; i < 16; i++) {
                if (i == u_num_stops - 1 && t > u_gradient_stops[i]) {
                    grad_color = u_gradient_colors[i];
                }
            }

            if (u_alphablend == 1) {
                final_color.rgb = mix(final_color.rgb, grad_color.rgb, grad_color.a);
            } else {
                final_color = grad_color;
            }
        }

        if (u_border_width > 0.0) {
            // See the ES3 fragment shader above for the inner-SDF fill/border
            // split this mirrors.
            float inner_r = max(r - u_border_width, 0.0);
            vec2 inner_half = max(half_size - vec2(u_border_width), vec2(0.0));
            float inner_dist = udRoundBox(p, inner_half, inner_r);
            float inner_coverage = clamp(0.5 - inner_dist, 0.0, 1.0);
            final_color = mix(u_border_color, final_color, inner_coverage);
        }

        if (u_hole_aa > 0.5) {
            if (u_hole_aa > 1.5) final_color.rgb *= final_color.a;
            final_color.a = coverage;
        } else {
            final_color.a *= coverage;
        }

        // See gshader.cpp's fragment shader for why this swap is here.
#ifdef DREAMNEXTGEN
        gl_FragColor = final_color;
#else
        gl_FragColor = final_color.bgra;
#endif

        if (u_coverage_pass == 1)
            gl_FragColor = vec4(0.0, 0.0, 0.0, coverage);
        else if (u_coverage_pass == 2)
            gl_FragColor.rgb *= coverage;
    }
)";

// ---------------------------------------------------------------------------

#if defined(HAVE_GLES3)
gAdvancedShader::gAdvancedShader() : m_program_id(0), m_vao(0), m_vbo(0) {}
#else
gAdvancedShader::gAdvancedShader() : m_program_id(0), m_vbo(0) {}
#endif

gAdvancedShader::~gAdvancedShader() {
	destroy();
}

void gAdvancedShader::destroy() {
#if defined(HAVE_GLES3)
	if (gles::isGLES3() && m_vao)
		glDeleteVertexArrays(1, &m_vao);
	m_vao = 0;
#endif
	if (m_vbo)
		glDeleteBuffers(1, &m_vbo);
	m_vbo = 0;
	if (m_program_id)
		glDeleteProgram(m_program_id);
	m_program_id = 0;
}

GLuint gAdvancedShader::compileShader(GLenum type, const char* source) {
	GLuint shader = glCreateShader(type);
	glShaderSource(shader, 1, &source, nullptr);
	glCompileShader(shader);

	GLint success;
	glGetShaderiv(shader, GL_COMPILE_STATUS, &success);
	if (!success) {
		GLchar info_log[512];
		glGetShaderInfoLog(shader, 512, nullptr, info_log);
		eDebug("[gAdvancedShader] compilation failed: %s", info_log);
		return 0;
	}
	return shader;
}

bool gAdvancedShader::init() {
#if defined(HAVE_GLES3)
	const char* vs_src = gles::isGLES3() ? vertex_shader_es3 : vertex_shader_es2;
	const char* fs_src = gles::isGLES3() ? fragment_shader_es3 : fragment_shader_es2;
#else
	const char* vs_src = vertex_shader_es2;
	const char* fs_src = fragment_shader_es2;
#endif

	GLuint vertex_shader = compileShader(GL_VERTEX_SHADER, vs_src);
	GLuint fragment_shader = compileShader(GL_FRAGMENT_SHADER, fs_src);

	if (!vertex_shader || !fragment_shader)
		return false;

	m_program_id = glCreateProgram();

	if (!gles::isGLES3()) {
		glBindAttribLocation(m_program_id, 0, "position");
	}

	glAttachShader(m_program_id, vertex_shader);
	glAttachShader(m_program_id, fragment_shader);
	glLinkProgram(m_program_id);

	{
		GLint link_ok = GL_FALSE;
		GLint max_frag_vectors = 0;
		glGetProgramiv(m_program_id, GL_LINK_STATUS, &link_ok);
		glGetIntegerv(GL_MAX_FRAGMENT_UNIFORM_VECTORS, &max_frag_vectors);
		eDebug("[gAdvancedShader] link status=%d max_fragment_uniform_vectors=%d", (int)link_ok, (int)max_frag_vectors);
		m_linked = (link_ok == GL_TRUE);
		if (!link_ok) {
			GLchar link_log[512];
			glGetProgramInfoLog(m_program_id, sizeof(link_log), nullptr, link_log);
			eDebug("[gAdvancedShader] link failed: %s", link_log);
		}
	}

	glDeleteShader(vertex_shader);
	glDeleteShader(fragment_shader);

	m_projection_location = glGetUniformLocation(m_program_id, "u_projection");
	m_rect_size_location = glGetUniformLocation(m_program_id, "u_rect_size");
	m_radius_location = glGetUniformLocation(m_program_id, "u_radius");
	m_edges_location = glGetUniformLocation(m_program_id, "u_edges");
	m_solid_color_location = glGetUniformLocation(m_program_id, "u_solid_color");
	m_border_width_location = glGetUniformLocation(m_program_id, "u_border_width");
	m_border_color_location = glGetUniformLocation(m_program_id, "u_border_color");
	m_alphablend_location = glGetUniformLocation(m_program_id, "u_alphablend");
	m_gradient_colors_location = glGetUniformLocation(m_program_id, "u_gradient_colors");
	m_gradient_stops_location = glGetUniformLocation(m_program_id, "u_gradient_stops");
	m_num_stops_location = glGetUniformLocation(m_program_id, "u_num_stops");
	m_gradient_orientation_location = glGetUniformLocation(m_program_id, "u_gradient_orientation");
	m_gradient_full_size_location = glGetUniformLocation(m_program_id, "u_gradient_full_size");
	m_hard_edge_location = glGetUniformLocation(m_program_id, "u_hard_edge");
	m_hole_aa_location = glGetUniformLocation(m_program_id, "u_hole_aa");
	m_coverage_pass_location = glGetUniformLocation(m_program_id, "u_coverage_pass");

	// ES2-only per-corner radius locations
	if (!gles::isGLES3()) {
		m_edges_tl_location = glGetUniformLocation(m_program_id, "u_r_tl");
		m_edges_tr_location = glGetUniformLocation(m_program_id, "u_r_tr");
		m_edges_bl_location = glGetUniformLocation(m_program_id, "u_r_bl");
		m_edges_br_location = glGetUniformLocation(m_program_id, "u_r_br");
	}

#if defined(HAVE_GLES3)
	if (gles::isGLES3()) {
		glGenVertexArrays(1, &m_vao);
		glBindVertexArray(m_vao);
	}
#endif

	glGenBuffers(1, &m_vbo);
	glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
	glBufferData(GL_ARRAY_BUFFER, sizeof(float) * 6 * 2, nullptr, GL_DYNAMIC_DRAW);
	glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 2 * sizeof(float), (void*)0);
	glEnableVertexAttribArray(0);

	glBindBuffer(GL_ARRAY_BUFFER, 0);
#if defined(HAVE_GLES3)
	if (gles::isGLES3())
		glBindVertexArray(0);
#endif

	return true;
}

void gAdvancedShader::bind() {
	glUseProgram(m_program_id);
}

void gAdvancedShader::bindVAO() {
#if defined(HAVE_GLES3)
	if (gles::isGLES3()) {
		glBindVertexArray(m_vao);
	} else
#endif
	{
		glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
		glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 2 * sizeof(float), (void*)0);
		glEnableVertexAttribArray(0);
	}
}

void gAdvancedShader::unbindVAO() {
#if defined(HAVE_GLES3)
	if (gles::isGLES3()) {
		glBindVertexArray(0);
	} else
#endif
	{
		glDisableVertexAttribArray(0);
	}
}

void gAdvancedShader::setResolution(float width, float height) {
	bind();
	float ortho[16] = {2.0f / width, 0.0f, 0.0f, 0.0f, 0.0f, -2.0f / height, 0.0f, 0.0f, 0.0f, 0.0f, -1.0f, 0.0f, -1.0f, 1.0f, 0.0f, 1.0f};
	glUniformMatrix4fv(m_projection_location, 1, GL_FALSE, ortho);
}

void gAdvancedShader::setHardEdge(bool hard) {
	bind();
	if (m_hard_edge_location >= 0)
		glUniform1f(m_hard_edge_location, hard ? 1.0f : 0.0f);
}

void gAdvancedShader::setHoleAA(int mode) {
	bind();
	if (m_hole_aa_location >= 0)
		glUniform1f(m_hole_aa_location, (float)mode);
}

void gAdvancedShader::drawAdvancedRect(float x, float y, float width, float height, int radius, uint8_t edges, const std::vector<gRGB>& gradient_colors, uint8_t orientation, bool alphablend, float alpha,
									   const gRGB& solid_color, int border_width, const gRGB& border_color, int gradient_full_size, bool replaceCoverage) {
	static int s_err_budget = 40;
	auto chk = [&](const char* stage) {
		const GLenum e = glGetError();
		if (e != GL_NO_ERROR && s_err_budget > 0) {
			--s_err_budget;
			eDebug("[gAdvancedShader] diag gl error 0x%x after %s (replace=%d radius=%d stops=%d)", (unsigned)e, stage, (int)replaceCoverage, radius, (int)gradient_colors.size());
		}
	};
	while (glGetError() != GL_NO_ERROR) {
	}
	bind();
	chk("bind");

	glUniform4f(m_rect_size_location, x, y, width, height);
	glUniform1f(m_radius_location, (float)radius);
	glUniform4f(m_solid_color_location, solid_color.r / 255.0f, solid_color.g / 255.0f, solid_color.b / 255.0f, 1.0f - (solid_color.a / 255.0f));
	glUniform1f(m_border_width_location, (float)border_width);
	glUniform4f(m_border_color_location, border_color.r / 255.0f, border_color.g / 255.0f, border_color.b / 255.0f, 1.0f - (border_color.a / 255.0f));

	if (gles::isGLES3()) {
		// ES3: pass as integer bitmask
		glUniform1i(m_edges_location, (int)edges);
	} else {
		// ES2: expand bitmask to four per-corner float uniforms (0.0 = sharp, radius = rounded)
		float r = (float)radius;
		glUniform1f(m_edges_tl_location, (edges & 1) ? r : 0.0f);
		glUniform1f(m_edges_tr_location, (edges & 2) ? r : 0.0f);
		glUniform1f(m_edges_bl_location, (edges & 4) ? r : 0.0f);
		glUniform1f(m_edges_br_location, (edges & 8) ? r : 0.0f);
	}

	if (gradient_colors.size() > 0) {
		glUniform1i(m_num_stops_location, gradient_colors.size());
		glUniform1i(m_gradient_orientation_location, orientation);
		glUniform1i(m_alphablend_location, alphablend ? 1 : 0);
		glUniform1f(m_gradient_full_size_location, (float)gradient_full_size);

		float colors[16 * 4];
		float stops[16];
		int stops_count = gradient_colors.size() > 16 ? 16 : gradient_colors.size();

		for (int i = 0; i < stops_count; i++) {
			colors[i * 4 + 0] = gradient_colors[i].r / 255.0f;
			colors[i * 4 + 1] = gradient_colors[i].g / 255.0f;
			colors[i * 4 + 2] = gradient_colors[i].b / 255.0f;
			colors[i * 4 + 3] = alphablend ? alpha : (1.0f - (gradient_colors[i].a / 255.0f));
			stops[i] = (float)i / (float)(stops_count - 1);
		}

		glUniform4fv(m_gradient_colors_location, stops_count, colors);
		glUniform1fv(m_gradient_stops_location, stops_count, stops);
	} else {
		glUniform1i(m_num_stops_location, 0);
	}

	float vertices[6][2] = {{x, y}, {x, y + height}, {x + width, y}, {x + width, y}, {x, y + height}, {x + width, y + height}};

	chk("uniforms");
	bindVAO();
	glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
	glBufferSubData(GL_ARRAY_BUFFER, 0, sizeof(vertices), vertices);
	chk("vbo");

	if (replaceCoverage && m_coverage_pass_location >= 0) {
		glEnable(GL_BLEND);
		glBlendEquationSeparate(GL_FUNC_ADD, GL_FUNC_ADD);

		glBlendFunc(GL_ZERO, GL_ONE_MINUS_SRC_ALPHA);
		glUniform1i(m_coverage_pass_location, 1);
		glDrawArrays(GL_TRIANGLES, 0, 6);
		chk("pass1");

		glBlendFunc(GL_ONE, GL_ONE);
		glUniform1i(m_coverage_pass_location, 2);
		glDrawArrays(GL_TRIANGLES, 0, 6);
		chk("pass2");

		glUniform1i(m_coverage_pass_location, 0);
		glBlendEquationSeparate(GL_FUNC_ADD, GL_FUNC_ADD);
		glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
	} else {
		if (m_coverage_pass_location >= 0)
			glUniform1i(m_coverage_pass_location, 0);
		glDrawArrays(GL_TRIANGLES, 0, 6);
		chk("draw");
	}

	unbindVAO();
}
