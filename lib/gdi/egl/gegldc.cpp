#include <dlfcn.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <vector>
#include <cstring>
#include <sstream>
#include <atomic>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <errno.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <lib/base/eerror.h>
#include <lib/base/init.h>
#include <lib/base/init_num.h>
#include <lib/gdi/egl/gegldc.h>
#include <lib/gdi/egl/gles_version.h>
#ifdef DREAMNEXTGEN
#include <lib/gdi/egl/platform/amlogic/amlogic_window_provider.h>
#endif
#include <lib/gdi/fb.h>
#include <lib/gdi/font.h>

#include <stdio.h>

static int s_dbg_mask = 0;

static void e2eglDbgRefresh()
{
	static int counter = 0;
	if ((counter++ % 30) != 0)
		return;
	int mask = 0;
	FILE *f = fopen("/tmp/e2egl-dbg", "r");
	if (f) {
		if (fscanf(f, "%d", &mask) != 1)
			mask = 0;
		fclose(f);
	}
	s_dbg_mask = mask;
}

#ifndef EGL_OPENGL_ES3_BIT_KHR
#define EGL_OPENGL_ES3_BIT_KHR 0x00000040
#endif
#ifndef GL_BGRA_EXT
#define GL_BGRA_EXT 0x80E1
#endif
#ifndef EGL_EXT_platform_base
typedef EGLSurface (EGLAPIENTRYP PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC)(EGLDisplay dpy, EGLConfig config, void *native_pixmap, const EGLint *attrib_list);
#endif

// The Dreambox V3D driver (dm820, dm7080) exports eglCreatePlatformPixmapSurfaceEXT as a symbol but
// does not return it from eglGetProcAddress(): look the exported symbol up directly in that case
static PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC getCreatePlatformPixmapSurface() {
	PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC fn = (PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC)eglGetProcAddress("eglCreatePlatformPixmapSurfaceEXT");
	if (!fn)
		fn = (PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC)dlsym(RTLD_DEFAULT, "eglCreatePlatformPixmapSurfaceEXT");
	return fn;
}

// Initialization is now managed by gEGLDCAutoInit in egl_init.cpp
// to support runtime fallback to FBDC/SDLDC.

bool gEGLDC::tryInitEGLSurface(int version, bool pixmap_mode)
{
	PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC pixmap_function =
		pixmap_mode ? getCreatePlatformPixmapSurface() : nullptr;

	if (pixmap_mode && !pixmap_function) {
		eDebug("[gEGLDC] eglCreatePlatformPixmapSurfaceEXT not available.");
		return false;
	}

	EGLint renderable_type = (version >= 3) ? EGL_OPENGL_ES3_BIT_KHR : EGL_OPENGL_ES2_BIT;
	eDebug("[gEGLDC] surface mode: %s", pixmap_mode ? "pixmap" : "window");
	EGLint surface_type_bit = pixmap_mode ? EGL_PIXMAP_BIT : EGL_WINDOW_BIT;

	const EGLint config_attribs[] = {
		EGL_SURFACE_TYPE, surface_type_bit,
		EGL_RENDERABLE_TYPE, renderable_type,
		EGL_RED_SIZE, 8,
		EGL_GREEN_SIZE, 8,
		EGL_BLUE_SIZE, 8,
		EGL_ALPHA_SIZE, 8,
		EGL_DEPTH_SIZE, 0,
		EGL_STENCIL_SIZE, 0,
		EGL_NONE
	};

	EGLint num_configs = 0;
	if (!eglChooseConfig(m_egl_display, config_attribs, &m_egl_config, 1, &num_configs) || num_configs == 0) {
		eDebug("[gEGLDC] no suitable EGL config found for GLES%d (%s).", version, pixmap_mode ? "pixmap" : "window");
		return false;
	}

	EGLint red_bits = 0, green_bits = 0, blue_bits = 0, alpha_bits = 0;
	eglGetConfigAttrib(m_egl_display, m_egl_config, EGL_RED_SIZE, &red_bits);
	eglGetConfigAttrib(m_egl_display, m_egl_config, EGL_GREEN_SIZE, &green_bits);
	eglGetConfigAttrib(m_egl_display, m_egl_config, EGL_BLUE_SIZE, &blue_bits);
	eglGetConfigAttrib(m_egl_display, m_egl_config, EGL_ALPHA_SIZE, &alpha_bits);
	eDebug("[gEGLDC] EGL config RGBA=%d/%d/%d/%d", red_bits, green_bits, blue_bits, alpha_bits);

	const EGLint context_attribs[] = {EGL_CONTEXT_CLIENT_VERSION, version, EGL_NONE};

	m_egl_context = eglCreateContext(m_egl_display, m_egl_config, EGL_NO_CONTEXT, context_attribs);
	if (m_egl_context == EGL_NO_CONTEXT) {
		eDebug("[gEGLDC] eglCreateContext for GLES%d failed (%s).", version, pixmap_mode ? "pixmap" : "window");
		return false;
	}

	for (int i = 0; i < MAX_EGL_SURFACES; ++i)
		m_egl_surfaces[i] = EGL_NO_SURFACE;

	m_page_count = pixmap_mode
		? std::max(1, std::min(m_window_provider->getPageCount(), MAX_EGL_SURFACES))
		: 1;

	auto cleanup = [this]() {
		for (int i = 0; i < MAX_EGL_SURFACES; ++i) {
			if (m_egl_surfaces[i] != EGL_NO_SURFACE) {
				eglDestroySurface(m_egl_display, m_egl_surfaces[i]);
				m_egl_surfaces[i] = EGL_NO_SURFACE;
			}
		}

		if (m_egl_context != EGL_NO_CONTEXT) {
			eglDestroyContext(m_egl_display, m_egl_context);
			m_egl_context = EGL_NO_CONTEXT;
		}

		m_page_count = 1;
		m_render_page = 0;
	};

	if (pixmap_mode) {
		for (int i = 0; i < m_page_count; ++i) {
			void* native_pixmap = m_window_provider->getNativePixmap(i);
			m_egl_surfaces[i] = pixmap_function(
				m_egl_display,
				m_egl_config,
				native_pixmap,
				nullptr);
			if (m_egl_surfaces[i] == EGL_NO_SURFACE) {
				EGLint error = eglGetError();
				eDebug("[gEGLDC] eglCreatePlatformPixmapSurfaceEXT failed for page %d: 0x%x", i, error);
				cleanup();
				return false;
			}
		}
	} else {
		EGLNativeWindowType native_window = m_window_provider->getNativeWindow();
		m_egl_surfaces[0] = eglCreateWindowSurface(
			m_egl_display,
			m_egl_config,
			native_window,
			nullptr);
		if (m_egl_surfaces[0] == EGL_NO_SURFACE) {
			EGLint error = eglGetError();
			eDebug("[gEGLDC] eglCreateWindowSurface failed: 0x%x", error);
			cleanup();
			return false;
		}
	}

	m_render_page = (m_page_count > 1) ? 1 : 0;
	if (!eglMakeCurrent(
		m_egl_display,
		m_egl_surfaces[m_render_page],
		m_egl_surfaces[m_render_page],
		m_egl_context)) {
		EGLint error = eglGetError();
		eDebug("[gEGLDC] eglMakeCurrent failed: 0x%x", error);
		cleanup();
		return false;
	}

	GLint framebuffer_alpha_bits = 0;
	glGetIntegerv(GL_ALPHA_BITS, &framebuffer_alpha_bits);
	eDebug("[gEGLDC] Default framebuffer alpha bits=%d", framebuffer_alpha_bits);

	return true;
}

// ---------------------------------------------------------------------------
// tryInitEGL – attempts to create an EGL context for a specific GLES version.
// Returns true on success.  On failure the EGL state is left clean so that the
// caller can immediately try again with a different version.
// ---------------------------------------------------------------------------
bool gEGLDC::tryInitEGL(int version) {
	// 1. get the native display from our platform provider
	EGLNativeDisplayType native_display = m_window_provider->getNativeDisplay();

	m_egl_display = eglGetDisplay(native_display);
	if (m_egl_display == EGL_NO_DISPLAY) {
		eDebug("[gEGLDC] error: eglGetDisplay failed.");
		return false;
	}

	// 2. initialize EGL (only on first call; harmless to call again)
	EGLint major, minor;
	if (!eglInitialize(m_egl_display, &major, &minor)) {
		eDebug("[gEGLDC] error: eglInitialize failed.");
		return false;
	}

	bool pixmap_mode = m_window_provider->usesPixmapSurface();
	eDebug("[gEGLDC] surface mode: %s", pixmap_mode ? "pixmap" : "window");
	EGLint surface_type_bit = pixmap_mode ? EGL_PIXMAP_BIT : EGL_WINDOW_BIT;

	if (pixmap_mode) {
		if (tryInitEGLSurface(version, true)) {
			m_pixmap_surface = true;
		} else if (m_window_provider->supportsWindowSurface()) {
			eDebug("[gEGLDC] Pixmap surface failed, retrying with window surface.");

			if (!tryInitEGLSurface(version, false))
				return false;

			m_pixmap_surface = false;
		} else {
			return false;
		}
	} else {
		if (!tryInitEGLSurface(version, false))
			return false;

		m_pixmap_surface = false;
	}

	m_gles_version = version;
	gles::version = m_gles_version;

	{
		const char* egl_ver = eglQueryString(m_egl_display, EGL_VERSION);
		const char* gl_ver = (const char*)glGetString(GL_VERSION);
		gles::eglVersionString = egl_ver ? egl_ver : "";
		gles::glesVersionString = gl_ver ? gl_ver : "";
		eDebug("[gEGLDC] EGL_VERSION=%s GL_VERSION=%s", egl_ver ? egl_ver : "(null)", gl_ver ? gl_ver : "(null)");
	}

	// The framebuffer provider starts displaying page 0, while EGL starts
	// rendering on page 1. Copy the currently displayed page into the first
	// render page before the first flip, otherwise page 1 starts empty and
	// the page rotation can erase the bootlogo.
	if (m_page_count > 1) {
		bool seeded = gpuCopyPageContent(0, m_render_page);

		if (!seeded) {
			if (eglMakeCurrent(m_egl_display, m_egl_surfaces[m_render_page], m_egl_surfaces[m_render_page], m_egl_context)) {
				m_window_provider->copyPageContent(0, m_render_page);
				seeded = true;
			}
		}

		eDebug("[EGLDC] initial page seed 0 -> %d success=%d", m_render_page, seeded ? 1 : 0);

		if (!eglMakeCurrent(m_egl_display, m_egl_surfaces[m_render_page], m_egl_surfaces[m_render_page], m_egl_context)) {
			eDebug("[gEGLDC] eglMakeCurrent after initial page seed failed: 0x%x", eglGetError());
			return false;
		}
	}

#ifdef DREAMNEXTGEN
	// the fbdev window surface buffers are not cleared by the driver: clear both of them
	// to transparent before anything is scanned out, so stale memory is not shown over the bootlogo
	if (m_page_count == 1) {
		glClearColor(0, 0, 0, 0);
		glClear(GL_COLOR_BUFFER_BIT);
		eglSwapBuffers(m_egl_display, m_egl_surfaces[0]);
		glClear(GL_COLOR_BUFFER_BIT);
		eglSwapBuffers(m_egl_display, m_egl_surfaces[0]);
	}
#endif

	// One-time dump of what this driver/hardware actually advertises, as
	// opposed to what the vendor SDK headers merely *declare* - header
	// presence (EGL_KHR_partial_update, EGL_KHR_fence_sync, etc. all exist
	// in eglext.h) says nothing about whether libvc5dream's V3D driver on
	// this specific box actually implements them. Logged once at startup so
	// this can be checked against the log rather than guessed at.
	{
		const char* egl_ext = eglQueryString(m_egl_display, EGL_EXTENSIONS);
		const char* gl_ext = (const char*)glGetString(GL_EXTENSIONS);
		eDebug("[gEGLDC] EGL_EXTENSIONS: %s", egl_ext ? egl_ext : "(null)");
		eDebug("[gEGLDC] GL_EXTENSIONS: %s", gl_ext ? gl_ext : "(null)");
	}

	return true;
}

static void e2eglCaptureThread();

// ---------------------------------------------------------------------------
// initEGL – cascades from GLES3 down to GLES2, then initialises shaders.
// ---------------------------------------------------------------------------
bool gEGLDC::initEGL() {
	// Try GLES3 first, fall back to GLES2
	if (!tryInitEGL(3)) {
		eDebug("[gEGLDC] GLES3 not available, falling back to GLES2.");
		if (!tryInitEGL(2)) {
			eDebug("[gEGLDC] error: neither GLES3 nor GLES2 could be initialised.");
			return false;
		}
	}

	// Publish the detected version so all shaders can query it
	gles::version = m_gles_version;
	eDebug("[gEGLDC] GLES%d context created.", m_gles_version);

	m_texture_manager.setDisplay(m_egl_display);

	// 7. basic GL state
	glViewport(0, 0, m_width, m_height);
	eglSwapInterval(m_egl_display, 1);

	// GL_BLEND and GL_SCISSOR_TEST are left enabled for the lifetime of the
	// context instead of being toggled on/off around every single opcode -
	// every draw call in this backend uses this same blend func, and for a
	// fully opaque source (alpha=1.0, the common case: solid fills,
	// backgrounds, non-alpha-blended blits) it produces exactly the same
	// result as blending disabled (src*1 + dst*0 == src), so there's no
	// correctness difference, only fewer state-change calls per frame.
	// Scissor is always set to the exact intended draw area immediately
	// before each draw (see setGlScissor() call sites), so a stale rect
	// left over from an earlier, unrelated opcode can never clip a draw
	// incorrectly. The one exception is gpuCopyPageContent()'s
	// glBlitFramebuffer(), which is also subject to the scissor test and
	// resets it to the full surface before blitting - see its comment.
	glEnable(GL_BLEND);
	// RGB always blends as normal "over" (GL_SRC_ALPHA,
	// GL_ONE_MINUS_SRC_ALPHA) - what makes a translucent widget visually
	// look tinted/composited against whatever real content (another
	// widget, the desktop) is behind it, exactly like gPixmap's own CPU
	// blendPixel() (gpixmap.cpp) does for the same case. The alpha channel
	// is different: this render target's own alpha is read by the
	// display's hardware compositor to decide how much of the video plane
	// shows through the OSD, and two genuinely different kinds of "blended"
	// draw need two different formulas there - see setAlphaBlendMode()
	// (called at every blend-enabling call site) for which and why. Default
	// to the "true" alphaBlend formula here since it's what the overwhelming
	// majority of blended draws (text, alphaBlend/alphaTest images) need;
	// callers that need the other one set it explicitly right before their
	// own draw.
	setAlphaBlendMode(true);
	glEnable(GL_SCISSOR_TEST);

	// 8. initialise shaders and resources
	if (!m_basic_shader.init()) {
		eFatal("[gEGLDC] failed to initialise basic shader!");
		return false;
	}
	if (!m_advanced_shader.init()) {
		eFatal("[gEGLDC] failed to initialise advanced shader!");
		return false;
	}
	if (!m_texture_shader.init()) {
		eFatal("[gEGLDC] failed to initialise texture shader!");
		return false;
	}
	if (!m_text_shader.init()) {
		eFatal("[gEGLDC] failed to initialise text shader!");
		return false;
	}
	if (!m_font_atlas.init()) {
		eFatal("[gEGLDC] failed to initialise font atlas!");
		return false;
	}

	// 9. upload projection matrices
	m_basic_shader.setResolution((float)m_width, (float)m_height);
	m_advanced_shader.setResolution((float)m_width, (float)m_height);
	m_texture_shader.setResolution((float)m_width, (float)m_height);
	m_text_shader.setResolution((float)m_width, (float)m_height);

	createFBO(m_width, m_height);
	eDebug("[gEGLDC] GLES%d successfully initialised (%dx%d)", m_gles_version, m_width, m_height);
	static std::once_flag s_cap_once;
	std::call_once(s_cap_once, [] { std::thread(e2eglCaptureThread).detach(); });
	return true;
}

// aio-grab asks for the OSD through this socket (protocol "E2EGL01", BGRA) before it falls back to /dev/fb0.
// The accept thread only signals a request; the frame itself is read back on the render thread in flip().
static std::atomic<bool> s_cap_req(false);
static std::mutex s_cap_mx;
static std::condition_variable s_cap_cv;
static std::vector<uint8_t> s_cap_buf;
static uint32_t s_cap_w = 0;
static uint32_t s_cap_h = 0;
static bool s_cap_ready = false;

static bool e2eglSendAll(int fd, const void *data, size_t len) {
	const uint8_t *p = (const uint8_t *)data;
	while (len) {
		ssize_t n = send(fd, p, len, MSG_NOSIGNAL);
		if (n < 0) {
			if (errno == EINTR)
				continue;
			return false;
		}
		p += n;
		len -= (size_t)n;
	}
	return true;
}

static void e2eglCaptureThread() {
	const char *path = "/tmp/e2egl-osd.socket";
	int lfd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (lfd < 0)
		return;
	struct sockaddr_un addr;
	memset(&addr, 0, sizeof(addr));
	addr.sun_family = AF_UNIX;
	strncpy(addr.sun_path, path, sizeof(addr.sun_path) - 1);
	unlink(path);
	if (bind(lfd, (struct sockaddr *)&addr, sizeof(addr)) < 0 || listen(lfd, 2) < 0) {
		close(lfd);
		return;
	}
	chmod(path, 0666);
	for (;;) {
		int cfd = accept(lfd, nullptr, nullptr);
		if (cfd < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		std::vector<uint8_t> buf;
		uint32_t w = 0, h = 0;
		{
			std::unique_lock<std::mutex> lk(s_cap_mx);
			s_cap_ready = false;
			s_cap_req = true;
			// the render thread only reaches flip() when something is drawn, so an idle screen would never
			// answer: queue a flush to wake it up
			gEGLDC *wake_dc = gEGLDC::getInstance();
			gRC *wake_rc = gRC::getInstance();
			if (wake_dc && wake_rc) {
				lk.unlock();
				gOpcode wake;
				wake.opcode = gOpcode::flush;
				wake_dc->AddRef();
				wake.dc = wake_dc;
				wake_rc->submit(wake);
				lk.lock();
			}
			s_cap_cv.wait_for(lk, std::chrono::milliseconds(1500), [] { return s_cap_ready; });
			s_cap_req = false;
			if (s_cap_ready) {
				buf.swap(s_cap_buf);
				w = s_cap_w;
				h = s_cap_h;
			}
		}
		if (!buf.empty()) {
			struct {
				char magic[8];
				uint32_t width;
				uint32_t height;
				uint32_t stride;
				uint32_t format;
			} header;
			memcpy(header.magic, "E2EGL01", 8);
			header.width = w;
			header.height = h;
			header.stride = w * 4;
			header.format = 1; // BGRA
			if (e2eglSendAll(cfd, &header, sizeof(header)))
				e2eglSendAll(cfd, buf.data(), buf.size());
		}
		close(cfd);
	}
	close(lfd);
}

static void e2eglCaptureFrame(GLuint fbo, int w, int h, bool unpremultiply) {
	std::vector<uint8_t> raw((size_t)w * h * 4);
	std::vector<uint8_t> out((size_t)w * h * 4);
	glBindFramebuffer(GL_FRAMEBUFFER, fbo);
	glPixelStorei(GL_PACK_ALIGNMENT, 4);
	glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, raw.data());
	for (int y = 0; y < h; ++y) {
		const uint8_t *src = raw.data() + (size_t)(h - 1 - y) * w * 4;
		uint8_t *dst = out.data() + (size_t)y * w * 4;
		// the FBO already holds BGRA byte order (see gtexture_manager.cpp), so no channel swap here
		memcpy(dst, src, (size_t)w * 4);
		if (unpremultiply) {
			for (int x = 0; x < w; ++x) {
				uint8_t *p = dst + (size_t)x * 4;
				const unsigned a = p[3];
				if (a > 0 && a < 255) {
					for (int c = 0; c < 3; ++c) {
						const unsigned v = (p[c] * 255u + a / 2) / a;
						p[c] = v > 255u ? 255u : (uint8_t)v;
					}
				}
			}
		}
	}
	std::lock_guard<std::mutex> lk(s_cap_mx);
	s_cap_buf.swap(out);
	s_cap_w = (uint32_t)w;
	s_cap_h = (uint32_t)h;
	s_cap_ready = true;
	s_cap_cv.notify_all();
}

bool gEGLDC::createFBO(int w, int h) {
	if (m_fbo != 0 && m_fbo_width == w && m_fbo_height == h)
		return true;
	destroyFBO();
	glGenFramebuffers(1, &m_fbo);
	glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
	glGenTextures(1, &m_fbo_texture);
	glBindTexture(GL_TEXTURE_2D, m_fbo_texture);
	glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, m_fbo_texture, 0);
	if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
		eDebug("[gEGLDC] FBO incomplete");
		destroyFBO();
		return false;
	}
	// the scissor test stays enabled for the life of the context and its box may be smaller than
	// this FBO (the default box is the initial window size): clear the whole texture
	const GLboolean scissor_was_on = glIsEnabled(GL_SCISSOR_TEST);
	glDisable(GL_SCISSOR_TEST);
	glClearColor(0, 0, 0, 0);
	glClear(GL_COLOR_BUFFER_BIT);
	if (scissor_was_on)
		glEnable(GL_SCISSOR_TEST);
	m_fbo_width = w;
	m_fbo_height = h;
	eDebug("[gEGLDC] FBO created %dx%d", w, h);
	return true;
}

void gEGLDC::destroyFBO() {
	if (m_anim_tex_before) { glDeleteTextures(1, &m_anim_tex_before); m_anim_tex_before = 0; }
	if (m_anim_fbo_before) { glDeleteFramebuffers(1, &m_anim_fbo_before); m_anim_fbo_before = 0; }
	fadeClear();
	if (m_anim_tex_after) { glDeleteTextures(1, &m_anim_tex_after); m_anim_tex_after = 0; }
	m_anim_pending = false;
	m_anim_running = false;
	m_anim_clean_pending = false;
	m_anim_layer_valid = false;
	m_anim_in_layer = false;
	if (m_anim_fbo_layer) { glDeleteFramebuffers(1, &m_anim_fbo_layer); m_anim_fbo_layer = 0; }
	if (m_anim_tex_layer) { glDeleteTextures(1, &m_anim_tex_layer); m_anim_tex_layer = 0; }
	if (m_fbo_texture) { glDeleteTextures(1, &m_fbo_texture); m_fbo_texture = 0; }
	if (m_fbo) { glDeleteFramebuffers(1, &m_fbo); m_fbo = 0; }
	m_fbo_width = 0;
	m_fbo_height = 0;
}

void gEGLDC::setGlScissor(const eRect& rect) {
	if (m_fbo) {
		int sx = rect.x();
		int sy = m_fbo_height - (rect.y() + rect.height());
		glScissor(sx, sy, rect.width(), rect.height());
	} else {
		float x_scale = (float)m_surface_width / (float)m_width;
		float y_scale = (float)m_surface_height / (float)m_height;
		int sx = (int)(rect.x() * x_scale);
		int sy = m_surface_height - (int)((rect.y() + rect.height()) * y_scale);
		int sw = (int)(rect.width() * x_scale);
		int sh = (int)(rect.height() * y_scale);
		glScissor(sx, sy, sw, sh);
	}
}

void gEGLDC::setAlphaBlendMode(bool trueAlphaBlend) {
	// RGB factors are identical either way - see the call sites' comments
	// and initEGL()'s for the full picture. Only the alpha factors differ:
	//
	// trueAlphaBlend: standard Porter-Duff "over" (dst factor
	// GL_ONE_MINUS_SRC_ALPHA) - out.a = src.a + dst.a*(1-src.a). Stacks
	// correctly (an opaque destination stays opaque; two translucent
	// layers compound) and matches gPixmap's own CPU blendPixel() alpha
	// math. This is what text glyphs, blitAlphaBlend/blitAlphaTest images,
	// and a rectangle drawn with genuine alphaBlend need: they're real
	// translucent *content*, and should still fully block the video plane
	// wherever they sit over already-opaque UI, exactly as they visually
	// appear to (tinted, not see-through-to-video).
	//
	// !trueAlphaBlend: dst factor GL_ZERO - out.a = src.a, unconditionally
	// overwriting whatever alpha was already in the framebuffer. This is
	// for draws that aren't really translucent *content* so much as a
	// deliberately-near-transparent hole with decoration - a video
	// widget's own rounded/bordered background (e.g. a "Pig" skin element
	// with backgroundColor close to fully transparent). eWidgetDesktop
	// still paints whatever opaque parent/screen background sits behind
	// such a widget first (see calcWidgetClipRegion(), which keeps a
	// rounded/alphaBlend widget's backdrop visible/painted specifically so
	// normal translucent widgets CAN blend against it) - accumulating
	// "over" that already-opaque destination can never read back as
	// anything but opaque, no matter how transparent the widget's own
	// color is, which defeats the whole point of a near-transparent video
	// window background. Ignoring the destination entirely instead makes
	// this draw's own alpha the absolute truth for video-plane visibility
	// at the pixels it touches.
	if (trueAlphaBlend)
		glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
	else
		glBlendFuncSeparate(m_pixmap_surface ? GL_ONE : GL_SRC_ALPHA, GL_ZERO, GL_ONE, GL_ZERO);

	static bool s_blend_logged[2] = {false, false};
	if (!s_blend_logged[trueAlphaBlend ? 1 : 0]) {
		s_blend_logged[trueAlphaBlend ? 1 : 0] = true;
		GLint src_rgb = 0, dst_rgb = 0, src_a = 0, dst_a = 0;
		glGetIntegerv(GL_BLEND_SRC_RGB, &src_rgb);
		glGetIntegerv(GL_BLEND_DST_RGB, &dst_rgb);
		glGetIntegerv(GL_BLEND_SRC_ALPHA, &src_a);
		glGetIntegerv(GL_BLEND_DST_ALPHA, &dst_a);
		eDebug("[gEGLDC] blend mode true=%d RGB=%x/%x Alpha=%x/%x", (int)trueAlphaBlend, (unsigned)src_rgb, (unsigned)dst_rgb, (unsigned)src_a, (unsigned)dst_a);
	}
	if (!s_blend_logged[trueAlphaBlend ? 1 : 0]) {
		s_blend_logged[trueAlphaBlend ? 1 : 0] = true;
		GLint src_a = 0, dst_a = 0;
		glGetIntegerv(GL_BLEND_SRC_ALPHA, &src_a);
		glGetIntegerv(GL_BLEND_DST_ALPHA, &dst_a);
		eDebug("[gEGLDC] blend mode true=%d src_alpha=0x%x dst_alpha=0x%x", (int)trueAlphaBlend, (unsigned)src_a, (unsigned)dst_a);
	}
}

void gEGLDC::executeFill(const gOpcode* op) {
	// A pending blit or text batch (see executeBlit()/renderGlyph()) hasn't
	// been drawn yet - flush both first so this fill lands in the correct
	// z-order relative to them, instead of ending up underneath content that
	// was actually submitted before it.
	flushBlitBatch();
	flushTextBatch();

	float r = m_foreground_color_rgb.r / 255.0f;
	float g = m_foreground_color_rgb.g / 255.0f;
	float b = m_foreground_color_rgb.b / 255.0f;
	float a = 1.0f - (m_foreground_color_rgb.a / 255.0f);
	if (!m_pixmap_surface) { r *= a; g *= a; b *= a; }

	eRect area = op->parm.fill->area;
	area.moveBy(m_current_offset);
	gRegion clip = m_current_clip & area;

	// The CPU/software renderer's gPixmap::fill() is a raw pixel overwrite
	// that never honors alpha (see its "*dst++ = col" loop in gpixmap.cpp) -
	// a plain fill/rectangle/clear opcode is expected to flatly overwrite
	// regardless of the color's alpha, matching that. Blend is left enabled
	// by default (see initEGL()) for the paths that always genuinely need
	// it (gradients, blits, text), so it must be explicitly turned off here
	// or a widget with a non-fully-opaque background color would start
	// alpha-blending with whatever stale content is already on screen
	// instead of overwriting it.
	glDisable(GL_BLEND);
	for (unsigned int i = 0; i < clip.rects.size(); ++i) {
		eRect r_area = clip.rects[i];
		setGlScissor(r_area);
		m_basic_shader.drawRect(r_area.x(), r_area.y(), r_area.width(), r_area.height(), r, g, b, a);
	}
	glEnable(GL_BLEND);
}

void gEGLDC::executeFillRegion(const gOpcode* op) {
	// See executeFill() above for why pending blit/text batches must flush first.
	flushBlitBatch();
	flushTextBatch();

	float r = m_foreground_color_rgb.r / 255.0f;
	float g = m_foreground_color_rgb.g / 255.0f;
	float b = m_foreground_color_rgb.b / 255.0f;
	float a = 1.0f - (m_foreground_color_rgb.a / 255.0f);
	if (!m_pixmap_surface) { r *= a; g *= a; b *= a; }

	gRegion region = op->parm.fillRegion->region;
	region.moveBy(m_current_offset);
	gRegion clip = m_current_clip & region;

	// See executeFill() above for why blend must be forced off here.
	glDisable(GL_BLEND);
	for (unsigned int i = 0; i < clip.rects.size(); ++i) {
		eRect r_area = clip.rects[i];
		setGlScissor(r_area);
		m_basic_shader.drawRect(r_area.x(), r_area.y(), r_area.width(), r_area.height(), r, g, b, a);
	}
	glEnable(GL_BLEND);
}

void gEGLDC::drawRoundedSolidRect(const gRegion& clip, const eRect& area, int radius, int edges, const gRGB& color) {
	const int corner = (int)std::ceil(std::min((float)radius, std::min(area.width(), area.height()) * 0.5f));

	if (corner <= 0)
		return;

	const int left = area.left();
	const int top = area.top();
	const int right = area.right();
	const int bottom = area.bottom();

	const eRect corners[4] = {
		(edges & 1) ? eRect(left, top, corner, corner) : eRect(),
		(edges & 2) ? eRect(right - corner, top, corner, corner) : eRect(),
		(edges & 4) ? eRect(left, bottom - corner, corner, corner) : eRect(),
		(edges & 8) ? eRect(right - corner, bottom - corner, corner, corner) : eRect()
	};

	const int top_left = corners[0].empty() ? left : left + corner;
	const int top_right = corners[1].empty() ? right : right - corner;
	const int bottom_left = corners[2].empty() ? left : left + corner;
	const int bottom_right = corners[3].empty() ? right : right - corner;

	const eRect bands[3] = {
		eRect(top_left, top, top_right - top_left, corner),
		eRect(left, top + corner, area.width(), area.height() - 2 * corner),
		eRect(bottom_left, bottom - corner, bottom_right - bottom_left, corner)
	};

	const float alpha = 1.0f - (color.a / 255.0f);
	float red = color.r / 255.0f;
	float green = color.g / 255.0f;
	float blue = color.b / 255.0f;

	if (!m_pixmap_surface) {
		red *= alpha;
		green *= alpha;
		blue *= alpha;
	}

	static const std::vector<gRGB> no_gradient;

	glEnable(GL_SCISSOR_TEST);

	for (unsigned int i = 0; i < clip.rects.size(); ++i) {
		const eRect visible = clip.rects[i] & area & eRect(0, 0, m_width, m_height);

		if (visible.empty())
			continue;

		glDisable(GL_BLEND);
		setGlScissor(visible);

		auto corner_inset = [corner](int row) {
			const float dy = (float)corner - ((float)row + 0.5f);
			return (int)std::floor((float)corner - std::sqrt(std::max(0.0f, (float)(corner * corner) - dy * dy)) + 0.5f);
		};

		for (int j = 0; j < 4; ++j) {
			if (corners[j].empty())
				continue;

			const bool is_right = (j & 1) != 0;
			const bool is_bottom = (j & 2) != 0;

			for (int row = 0; row < corner;) {
				const int inset = corner_inset(row);
				int run = 1;

				while (row + run < corner && corner_inset(row + run) == inset)
					++run;

				const int x0 = is_right ? right - corner : left + inset;
				const int x1 = is_right ? right - inset : left + corner;
				const int y0 = is_bottom ? bottom - row - run : top + row;
				const eRect span = eRect(x0, y0, x1 - x0, run) & visible;

				if (!span.empty())
					m_basic_shader.drawRect(span.x(), span.y(), span.width(), span.height(), red, green, blue, alpha);

				row += run;
			}
		}

		for (int j = 0; j < 3; ++j) {
			const eRect draw = bands[j] & visible;

			if (draw.empty())
				continue;

			setGlScissor(draw);

			m_basic_shader.drawRect(
				draw.x(), draw.y(), draw.width(), draw.height(),
				red, green, blue, alpha
			);
		}
	}

	glEnable(GL_BLEND);
	glDisable(GL_SCISSOR_TEST);
}

void gEGLDC::executeRectangle(const gOpcode* op) {
	// gDC::exec()'s own gOpcode::rectangle handling (grc.cpp) always resets
	// m_border_width/m_radius/m_radius_edges/the gradient state after every
	// rectangle draw so it never leaks into the next one - this backend
	// intercepts gOpcode::rectangle entirely (see exec()'s switch below) and
	// never calls through to gDC::exec() for it, so it must repeat that same
	// reset itself, on every return path (including the empty-clip one
	// below, which grc.cpp's equivalent also reaches unconditionally since
	// the reset there runs after gPixmap::drawRectangle() regardless of
	// whether that call's region ended up empty).
	if (m_current_clip.rects.empty()) {
		m_border_width = 0;
		m_radius = 0;
		m_radius_edges = 0;
		m_gradient_orientation = 0;
		m_gradient_fullSize = 0;
		m_gradient_alphablend = false;
		m_gradient_colors.clear();
		return;
	}

	// See executeFill() above for why pending blit/text batches must flush first.
	flushBlitBatch();
	flushTextBatch();

	if ((m_radius > 0 || m_gradient_colors.size() > 0 || m_border_width > 0) && m_advanced_shader.isLinked()) {
		// useNew is eWidget.cpp's own proxy for "is this rectangle genuinely
		// alphaBlend" (see setAlphaBlendMode()'s comment) - it's literally
		// what gets passed as m_alphaBlend at every drawRectangle() call
		// site in lib/gui/ewidget.cpp.
		bool rect_blend = false;
		bool replace_coverage = false;

#if defined(HWDM7080) || defined(HWDM820)
		const bool has_gradient = !m_gradient_colors.empty();

		if (m_border_width > 0) {
			rect_blend = op->parm.rectangle->useNew || m_radius > 0 || (has_gradient && m_gradient_alphablend);
		} else {
			rect_blend = op->parm.rectangle->useNew || (has_gradient && m_gradient_alphablend);
		}

		replace_coverage = m_border_width == 0 && m_radius > 0 && !rect_blend;

		setAlphaBlendMode(rect_blend);
		m_advanced_shader.setHoleAA(0);
		m_advanced_shader.setHardEdge(false);

#else
		rect_blend = !gles::isGLES3() && !m_gradient_colors.empty() && m_gradient_orientation != 0 ? m_gradient_alphablend > 0 : op->parm.rectangle->useNew;

		setAlphaBlendMode(rect_blend);

		const bool hole_aa = m_pixmap_surface && !rect_blend && m_radius > 0 && m_gradient_colors.empty() && m_border_width == 0;

		if (hole_aa) {
			glBlendColor(0.0f, 0.0f, 0.0f, 1.0f - (m_background_color_rgb.a / 255.0f));
			glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_CONSTANT_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
		}

		m_advanced_shader.setHoleAA(hole_aa ? 1 : 0);
		m_advanced_shader.setHardEdge(!rect_blend && !hole_aa);
#endif
		eDebug("[gEGLDC] rounded rect radius=%d edges=0x%x useNew=%d pixmap=%d replaceCoverage=%d bgAlpha=%u gradient=%u border=%d GL_BLEND=%d", m_radius, (unsigned)m_radius_edges, (int)op->parm.rectangle->useNew, (int)m_pixmap_surface, (int)replace_coverage, (unsigned)m_background_color_rgb.a, (unsigned)m_gradient_colors.size(), m_border_width, (int)glIsEnabled(GL_BLEND));
#if defined(HWDM7080) || defined(HWDM820)
		if (replace_coverage && !m_pixmap_surface) {
			eRect area = op->parm.rectangle->area;
			area.moveBy(m_current_offset);

			const gRegion clip = m_current_clip & area;

			drawRoundedSolidRect(clip, area, m_radius, m_radius_edges, m_background_color_rgb);
		} else
#endif
		{
			for (unsigned int i = 0; i < m_current_clip.rects.size(); ++i) {
				setGlScissor(m_current_clip.rects[i]);

				m_advanced_shader.drawAdvancedRect(
					op->parm.rectangle->area.x() + m_current_offset.x(),
					op->parm.rectangle->area.y() + m_current_offset.y(),
					op->parm.rectangle->area.width(),
					op->parm.rectangle->area.height(),
					m_radius,
					m_radius_edges,
					m_gradient_colors,
					m_gradient_orientation,
					m_gradient_alphablend > 0,
					1.0f - (m_background_color_rgb.a / 255.0f),
					m_background_color_rgb,
					m_border_width,
					m_border_color,
					m_gradient_fullSize,
					replace_coverage
				);
			}
		}

		if (replace_coverage)
			setAlphaBlendMode(rect_blend);
	} else {
		float r = m_background_color_rgb.r / 255.0f;
		float g = m_background_color_rgb.g / 255.0f;
		float b = m_background_color_rgb.b / 255.0f;
		float a = 1.0f - (m_background_color_rgb.a / 255.0f);
		if (!m_pixmap_surface && !op->parm.rectangle->useNew) { r *= a; g *= a; b *= a; }

		if (op->parm.rectangle->useNew) {
			setAlphaBlendMode(true);
			glEnable(GL_BLEND);
		} else {
			glDisable(GL_BLEND);
		}

		for (unsigned int i = 0; i < m_current_clip.rects.size(); ++i) {
			setGlScissor(m_current_clip.rects[i]);
			m_basic_shader.drawRect(op->parm.rectangle->area.x() + m_current_offset.x(), op->parm.rectangle->area.y() + m_current_offset.y(), op->parm.rectangle->area.width(),
									op->parm.rectangle->area.height(), r, g, b, a);
		}
		glEnable(GL_BLEND);
	}

	m_border_width = 0;
	m_radius = 0;
	m_radius_edges = 0;
	m_gradient_orientation = 0;
	m_gradient_fullSize = 0;
	m_gradient_alphablend = false;
	m_gradient_colors.clear();
}

void gEGLDC::executeClear(const gOpcode* op) {
	// See executeFill() above for why pending blit/text batches must flush first.
	flushBlitBatch();
	flushTextBatch();

	if ((s_dbg_mask & 8) && !m_current_clip.rects.empty())
		eDebug("[gEGLDC] dbg clear rect=%d,%d %dx%d argb=%u,%u,%u,%u", m_current_clip.rects[0].x(), m_current_clip.rects[0].y(),
			m_current_clip.rects[0].width(), m_current_clip.rects[0].height(), (unsigned)m_background_color_rgb.a,
			(unsigned)m_background_color_rgb.r, (unsigned)m_background_color_rgb.g, (unsigned)m_background_color_rgb.b);

	float r = m_background_color_rgb.r / 255.0f;
	float g = m_background_color_rgb.g / 255.0f;
	float b = m_background_color_rgb.b / 255.0f;
	float a = 1.0f - (m_background_color_rgb.a / 255.0f);
	if (!m_pixmap_surface) { r *= a; g *= a; b *= a; }

	// A widget that hides/repaints submits a gOpcode::clear for its own
	// area, but NOT necessarily a new gOpcode::renderText if it no longer
	// has any text to draw there. Since text is composited from a
	// completely separate overlay (m_pixmap's texture, see
	// gOpcode::renderText below) rather than drawn into this same GPU
	// target, clearing the background alone does not erase any
	// previously-composited text sitting at this location - it would just
	// stay visible forever (e.g. an infobar that "doesn't disappear").
	//
	// m_text_overlay_region tracks the union of every area
	// compositeTextOverlay() has painted into that hasn't since been erased
	// here. The overwhelming majority of clears (list row highlights,
	// scrolling backgrounds, plain-color fills) never touched any text and
	// can skip the erase-and-recomposite work below entirely - only pay for
	// it when this clear's area actually overlaps something the overlay
	// drew.
	GLuint overlay_tex = m_pixmap->surface->gl_texture_id;
	bool maybe_has_overlay = overlay_tex != 0 && !m_text_overlay_region.empty();

	// The blend func's alpha factors are global GL state that persists
	// across opcodes (see setAlphaBlendMode()) - an earlier rectangle/blit
	// in this same frame may have left it in the "not true alphaBlend"
	// mode, which would be wrong for this recomposite: it's uploading real
	// per-pixel-alpha rendered text/border content back onto the screen,
	// same as flushTextBatch()/compositeTextOverlay(), so it needs the
	// normal accumulating formula.
	if (maybe_has_overlay)
		setAlphaBlendMode(true);

	for (unsigned int i = 0; i < m_current_clip.rects.size(); ++i) {
		eRect area = m_current_clip.rects[i];
		setGlScissor(area);
		// See executeFill()'s comment: this flat background overwrite must
		// not blend with whatever's already on screen, matching the CPU
		// renderer's raw-overwrite clear semantics - unlike the erase/
		// recomposite block below, which is genuinely alpha-aware and
		// relies on blend being enabled (the default - see initEGL()).
		glDisable(GL_BLEND);
		m_basic_shader.drawRect(area.x(), area.y(), area.width(), area.height(), r, g, b, a);
		glEnable(GL_BLEND);

		if (!maybe_has_overlay)
			continue;

		gRegion overlap = gRegion(area) & m_text_overlay_region;
		if (overlap.empty())
			continue;

		int pw = m_pixmap->size().width();
		int ph = m_pixmap->size().height();
		uint8_t* base = (uint8_t*)m_pixmap->surface->data;
		int stride = pw * 4;

		for (unsigned int j = 0; j < overlap.rects.size(); ++j) {
			eRect erase_area = overlap.rects[j];
			int left = std::max(0, erase_area.left());
			int top = std::max(0, erase_area.top());
			int right = std::min(pw, erase_area.left() + erase_area.width());
			int bottom = std::min(ph, erase_area.top() + erase_area.height());
			if (right <= left || bottom <= top)
				continue;

			for (int y = top; y < bottom; ++y)
				memset(base + (size_t)y * stride + (size_t)left * 4, 0, (size_t)(right - left) * 4);

			glBindTexture(GL_TEXTURE_2D, overlay_tex);
			glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
			glTexSubImage2D(GL_TEXTURE_2D, 0, 0, top, pw, bottom - top, GL_RGBA, GL_UNSIGNED_BYTE, base + (size_t)top * stride);

			setGlScissor(eRect(left, top, right - left, bottom - top));
			m_texture_shader.drawTexture(0, 0, (float)m_width, (float)m_height, overlay_tex);
		}

		m_text_overlay_region -= overlap;
	}
}

void gEGLDC::executeLine(const gOpcode* op) {
	float r = m_foreground_color_rgb.r / 255.0f;
	float g = m_foreground_color_rgb.g / 255.0f;
	float b = m_foreground_color_rgb.b / 255.0f;
	float a = 1.0f - (m_foreground_color_rgb.a / 255.0f);
	if (!m_pixmap_surface) { r *= a; g *= a; b *= a; }

	if (m_current_clip.rects.empty())
		return;

	// See executeFill()'s comment for why pending blit/text batches must flush first.
	flushBlitBatch();
	flushTextBatch();

	// See executeFill()'s comment: gPixmap::line() is a raw-overwrite
	// Bresenham rasterizer with no alpha blending, so this must match.
	glDisable(GL_BLEND);
	for (unsigned int i = 0; i < m_current_clip.rects.size(); ++i) {
		setGlScissor(m_current_clip.rects[i]);
		m_basic_shader.drawLine(op->parm.line->start.x() + m_current_offset.x(), op->parm.line->start.y() + m_current_offset.y(), op->parm.line->end.x() + m_current_offset.x(),
								op->parm.line->end.y() + m_current_offset.y(), r, g, b, a);
	}
	glEnable(GL_BLEND);
}

void gEGLDC::executeBlit(const gOpcode* opcode) {
	const gOpcode::para::pblit* op = opcode->parm.blit;

	// gPainter::blit() (grc.cpp) AddRef()s op->pixmap when it queues this
	// opcode, precisely so the pixmap survives even if its last Python/C++
	// reference goes away before the render thread gets around to processing
	// this blit. gDC::exec()'s generic (non-EGL) blit case (grc.cpp) balances
	// that with pixmap->Release() plus delete o->parm.blit once it's done -
	// but gEGLDC::exec() calls executeBlit() directly instead of going
	// through gDC::exec()'s switch, and this function never did either of
	// those. Every single blit through this backend - not just the first
	// time a given pixmap is drawn, EVERY draw of it - permanently leaked one
	// AddRef() (and the heap-allocated pblit struct itself), so a pixmap's
	// underlying refcount could never reach zero no matter how thoroughly
	// its Python/C++ owners let go of it: it had already accumulated more
	// AddRef()s than any amount of caller-side cleanup could ever release.
	// That's what made gSurface::~gSurface() (and with it, the GPU texture
	// release in gTextureManager) never run - not a missing-check bug in any
	// specific caller, but every blit call site leaking equally, just at a
	// rate proportional to how often each was actually drawn (which is why
	// eListbox's orGrid content, redrawing many distinct large images far
	// more often than a typical orVertical/orHorizontal list, exhausted
	// GPU/ION memory so much faster despite going through the exact same
	// leak). This guard's destructor runs on every exit path below,
	// including every early return, so it always releases exactly the one
	// reference/allocation this specific opcode is responsible for.
	struct BlitOpcodeGuard {
		const gOpcode::para::pblit* op;
		int& radius;
		uint8_t& radius_edges;
		~BlitOpcodeGuard() {
			radius = 0;
			radius_edges = 0;
			if (op->pixmap)
				op->pixmap->Release();
			delete op;
		}
	} guard{op, m_radius, m_radius_edges};

	if (!op->pixmap)
		return;

	if ((op->flags & gPixmap::blitAlphaBlend) && op->pixmap->surface) {
		static int s_alpha_blit_debug = 0;
		if (s_alpha_blit_debug++ < 10) {
			const gUnmanagedSurface *surface = op->pixmap->surface;
			eSize size = op->pixmap->size();
			int min_alpha = 256, max_alpha = -1;

			if (surface->bpp == 32) {
				const uint8_t *base = (const uint8_t *)surface->data;
				for (int y = 0; y < size.height(); ++y) {
					const gRGB *row = (const gRGB *)(base + y * surface->stride);
					for (int x = 0; x < size.width(); ++x) {
						min_alpha = std::min(min_alpha, (int)row[x].a);
						max_alpha = std::max(max_alpha, (int)row[x].a);
					}
				}
			} else if (surface->bpp == 8 && surface->clut.data) {
				for (int i = 0; i < surface->clut.colors; ++i) {
					int alpha = 255 - surface->clut.data[i].a;
					min_alpha = std::min(min_alpha, alpha);
					max_alpha = std::max(max_alpha, alpha);
				}
			}

			eDebug("[gEGLDC] Alpha pixmap flags=0x%x bpp=%d size=%dx%d alpha=%d..%d",
				op->flags, surface->bpp, size.width(), size.height(), min_alpha, max_alpha);
		}
	}

	// Reclaim any textures already queued for deletion (their source
	// gPixmap died - e.g. Python replaced a grid/list entry's pixmap
	// reference on redraw, see gSurface::~gSurface() in gpixmap.cpp)
	// BEFORE getTexture() below potentially allocates GPU memory for a new
	// one. processDeletions() is normally only reached once per real frame
	// (at gOpcode::flush/flip, see exec()'s switch), which is too late for
	// this specific ordering problem: a widget that rebuilds its content
	// (a content grid navigating to a new selection, say) releases its OLD
	// pixmaps - which queues their textures for deletion - and then
	// submits blit opcodes for the NEW ones, ALL within the same frame,
	// before that frame's own flush/flip is ever reached. Deletion only
	// happening at the end meant the old and new textures were both
	// GPU-resident simultaneously for the whole frame instead of the old
	// one's memory being reclaimed first - a transient doubling of GPU
	// texture memory that's exactly what a content grid with many visible,
	// uncached, per-item images (poster art, thumbnails - anything not
	// going through PixmapCache) would hit on every navigation step. Cheap
	// when there's nothing queued (a mutex lock + empty check - see
	// gTextureManager::processDeletions()), so safe to call this often.
	m_texture_manager.processDeletions();

	GLuint tex_id = m_texture_manager.getTexture(op->pixmap);
	if (tex_id == 0)
		return;

	// Replicate gPixmap::blit()'s (gpixmap.cpp) own position/size resolution
	// exactly - that CPU function is this codebase's ground truth for what
	// the blitScale/blitKeepAspectRatio/alignment flags mean, and this
	// backend has to match it since a plain (non-blitScale) blit's
	// op->position is NOT a real target size to stretch to: callers like
	// ePixmap::event(evtPaint) (lib/gui/epixmap.cpp) always pass the
	// widget's full box as position regardless of whether scaling was
	// actually requested, with only the flags bit distinguishing the two -
	// unconditionally treating position as the destination size (as this
	// used to) force-stretched/distorted every non-scaled icon to its
	// widget's box and silently dropped blitKeepAspectRatio's letterboxing
	// for every scaled one.
	const eSize src_size = op->pixmap->size();
	eRect pos = op->position;

	if (!(op->flags & gPixmap::blitScale)) {
		// pos' size is ignored if left or top aligning; if its size isn't
		// set, centre/right/bottom aligning is ignored.
		if (pos.size().isValid()) {
			eRect box = pos;
			if (op->flags & gPixmap::blitHAlignCenter)
				pos.setLeft(box.left() + (box.width() - src_size.width()) / 2);
			else if (op->flags & gPixmap::blitHAlignRight)
				pos.setLeft(box.right() - src_size.width());

			if (op->flags & gPixmap::blitVAlignCenter)
				pos.setTop(box.top() + (box.height() - src_size.height()) / 2);
			else if (op->flags & gPixmap::blitVAlignBottom)
				pos.setTop(box.bottom() - src_size.height());
		}
		pos.setWidth(src_size.width());
		pos.setHeight(src_size.height());
	} else if (pos.size() != src_size && (op->flags & gPixmap::blitKeepAspectRatio) && src_size.width() > 0 && src_size.height() > 0) {
		eRect box = pos;
		// Compare box.width()/src.width() vs box.height()/src.height()
		// without floating point, the same comparison gPixmap::blit() makes
		// via its FIX-point scale_x/scale_y - cross-multiply instead.
		if ((long long)box.width() * src_size.height() > (long long)box.height() * src_size.width()) {
			// vertical is full height, shrink horizontal to preserve aspect
			int w = src_size.width() * box.height() / src_size.height();
			pos.setWidth(w);
			if (op->flags & gPixmap::blitHAlignCenter)
				pos.moveBy((box.width() - w) / 2, 0);
			else if (op->flags & gPixmap::blitHAlignRight)
				pos.moveBy(box.width() - w, 0);
		} else {
			// horizontal is full width, shrink vertical to preserve aspect
			int h = src_size.height() * box.width() / src_size.width();
			pos.setHeight(h);
			if (op->flags & gPixmap::blitVAlignCenter)
				pos.moveBy(0, (box.height() - h) / 2);
			else if (op->flags & gPixmap::blitVAlignBottom)
				pos.moveBy(0, box.height() - h);
		}
	}
	// else: blitScale is set and either pos already equals src_size, or
	// blitKeepAspectRatio wasn't requested - pos is already the correct
	// (possibly non-uniformly stretched) target rect as given.

	pos.moveBy(m_current_offset);

	bool scaled_blit = (op->flags & gPixmap::blitScale) != 0 && pos.size() != src_size;

	if (s_dbg_mask & 8) {
		int min_a = 256, max_a = -1;
		const gUnmanagedSurface *ds = op->pixmap->surface;
		if (ds && ds->bpp == 32) {
			const uint8_t *dbase = (const uint8_t *)ds->data;
			for (int yy = 0; yy < src_size.height(); yy += 3) {
				const gRGB *drow = (const gRGB *)(dbase + yy * ds->stride);
				for (int xx = 0; xx < src_size.width(); xx += 3) {
					min_a = std::min(min_a, (int)drow[xx].a);
					max_a = std::max(max_a, (int)drow[xx].a);
				}
			}
		}
		eDebug("[gEGLDC] dbg blit flags=0x%x src=%dx%d dst=%d,%d %dx%d scaled=%d radius=%d clips=%d alpha=%d..%d",
			op->flags, src_size.width(), src_size.height(), pos.x(), pos.y(), pos.width(), pos.height(),
			scaled_blit ? 1 : 0, m_radius, (int)m_current_clip.rects.size(), min_a, max_a);
	}

	if (s_dbg_mask & 8) {
		int min_a = 256, max_a = -1;
		const gUnmanagedSurface *ds = op->pixmap->surface;
		if (ds && ds->bpp == 32) {
			const uint8_t *dbase = (const uint8_t *)ds->data;
			for (int yy = 0; yy < src_size.height(); yy += 3) {
				const gRGB *drow = (const gRGB *)(dbase + yy * ds->stride);
				for (int xx = 0; xx < src_size.width(); xx += 3) {
					min_a = std::min(min_a, (int)drow[xx].a);
					max_a = std::max(max_a, (int)drow[xx].a);
				}
			}
		}
		eDebug("[gEGLDC] dbg blit flags=0x%x src=%dx%d dst=%d,%d %dx%d scaled=%d radius=%d clips=%d alpha=%d..%d",
			op->flags, src_size.width(), src_size.height(), pos.x(), pos.y(), pos.width(), pos.height(),
			scaled_blit ? 1 : 0, m_radius, (int)m_current_clip.rects.size(), min_a, max_a);
	}

	gRegion clip;
	if (op->clip.valid()) {
		eRect c = op->clip;
		c.moveBy(m_current_offset);
		clip = gRegion(c) & m_current_clip;
	} else {
		clip = m_current_clip;
	}

	if (clip.rects.empty())
		return;

	// Unlike our own solid-color fills (where we compute alpha=1.0 ourselves
	// for "opaque"), a plain blit's alpha comes from the source pixmap's own
	// data, which this backend doesn't control - a caller that didn't pass
	// blitAlphaBlend/blitAlphaTest wants a fast, fully opaque copy that
	// ignores whatever the source's alpha channel happens to contain, so
	// blend must stay data-independent rather than being left always-on
	// like scissor.
	bool enable_blend = (op->flags & (gPixmap::blitAlphaBlend | gPixmap::blitAlphaTest)) || (m_radius > 0);

	// See setAlphaBlendMode()'s comment. A blit's own blitAlphaBlend/
	// blitAlphaTest flag means the source pixmap's alpha is genuine
	// translucent content (icons with soft edges, etc.) - the accumulating
	// formula. A blit that's only blending because of a corner radius
	// (rounding forces blend on so the SDF edge anti-aliases smoothly, even
	// for an otherwise fully opaque image) isn't declaring itself
	// translucent content in that same sense, so it gets the other formula
	// - harmless for its opaque interior (src.a=1 either way) and only
	// matters for the 1px rounded-corner AA fringe.
	bool true_alpha_blend = (op->flags & (gPixmap::blitAlphaBlend | gPixmap::blitAlphaTest)) != 0;

	bool filter_linear = scaled_blit;

	glBindTexture(GL_TEXTURE_2D, tex_id);

	float x = pos.x();
	float y = pos.y();
	float width = pos.width();
	float height = pos.height();

	// Batching needs exactly one scissor rect (a batched draw call has only
	// one active scissor for every quad in it) and no rounding (the texture
	// shader's corner SDF uses a single u_rect_size uniform sized for one
	// quad - wrong for every quad but the first in a batch). Anything else
	// falls back to the original immediate per-rect draw.
	bool can_batch = clip.rects.size() == 1 && m_radius <= 0;

	if (!can_batch) {
		flushBlitBatch();
		flushTextBatch();

		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filter_linear ? GL_LINEAR : GL_NEAREST);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filter_linear ? GL_LINEAR : GL_NEAREST);

		if (enable_blend) {
			setAlphaBlendMode(true_alpha_blend);
			glEnable(GL_BLEND);
		} else if (!m_pixmap_surface) {
			setAlphaBlendMode(false);
			glEnable(GL_BLEND);
		} else
			glDisable(GL_BLEND);
		for (unsigned int i = 0; i < clip.rects.size(); ++i) {
			setGlScissor(clip.rects[i]);
			m_texture_shader.drawTexture(x, y, width, height, tex_id, 1.0f, m_radius, m_radius_edges);
		}
		if (!enable_blend)
			glEnable(GL_BLEND);
		return;
	}

	const eRect& r = clip.rects[0];
	bool state_changed = m_blit_batch_active && (tex_id != m_blit_batch_tex_id || enable_blend != m_blit_batch_blend || true_alpha_blend != m_blit_batch_true_alpha || filter_linear != m_blit_batch_filter_linear || r != m_blit_batch_clip);
	bool full = m_blit_batch_buffer.size() >= (size_t)gTextureShader::kMaxBatchQuads * 24;
	if (state_changed || full)
		flushBlitBatch();

	if (!m_blit_batch_active) {
		// Starting a fresh blit batch: flush any pending text batch first so
		// text queued *before* this blit (e.g. a label drawn just before an
		// icon in the same row) still draws before it, not after - see
		// executeFill()'s comment for the general reasoning.
		flushTextBatch();
		m_blit_batch_tex_id = tex_id;
		m_blit_batch_blend = enable_blend;
		m_blit_batch_true_alpha = true_alpha_blend;
		m_blit_batch_filter_linear = filter_linear;
		m_blit_batch_clip = r;
		m_blit_batch_active = true;

		glBindTexture(GL_TEXTURE_2D, m_blit_batch_tex_id);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, m_blit_batch_filter_linear ? GL_LINEAR : GL_NEAREST);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, m_blit_batch_filter_linear ? GL_LINEAR : GL_NEAREST);
	}

	// x, y, u, v per vertex - same layout/winding as gTextureShader::drawTexture().
	float quad[24] = {x,		 y,			 0.0f, 0.0f, x,			y + height, 0.0f, 1.0f, x + width, y,			 1.0f, 0.0f,
					  x + width, y,			 1.0f, 0.0f, x,			y + height, 0.0f, 1.0f, x + width, y + height, 1.0f, 1.0f};
	m_blit_batch_buffer.insert(m_blit_batch_buffer.end(), quad, quad + 24);
}

void gEGLDC::flushBlitBatch() {
	if (!m_blit_batch_active)
		return;
	m_blit_batch_active = false;

	if (m_blit_batch_buffer.empty())
		return;

	if (m_blit_batch_blend) {
		setAlphaBlendMode(m_blit_batch_true_alpha);
		glEnable(GL_BLEND);
	} else if (!m_pixmap_surface) {
		setAlphaBlendMode(false);
		glEnable(GL_BLEND);
	} else
		glDisable(GL_BLEND);

	setGlScissor(m_blit_batch_clip);

	glBindTexture(GL_TEXTURE_2D, m_blit_batch_tex_id);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, m_blit_batch_filter_linear ? GL_LINEAR : GL_NEAREST);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, m_blit_batch_filter_linear ? GL_LINEAR : GL_NEAREST);

	int vertex_count = (int)(m_blit_batch_buffer.size() / 4);
	m_texture_shader.drawBatch(m_blit_batch_buffer.data(), vertex_count, m_blit_batch_tex_id, 1.0f);

	if (!m_blit_batch_blend)
		glEnable(GL_BLEND);

	m_blit_batch_buffer.clear();
}

bool gEGLDC::renderGlyph(const ePoint& pos, const uint8_t* data, int width, int height, int pitch, const gRGB& color, uint64_t glyph_key) {
	if (!isInitialized())
		return false; // let eTextPara::blit() (font.cpp) fall back to its CPU path

	if (width <= 0 || height <= 0)
		return true; // nothing to draw (e.g. a space), but this glyph *is* handled

	if (m_text_batch_buffer.empty()) {
		// Starting a fresh text batch: flush any pending blit batch first so
		// a blit queued *before* this text (e.g. an icon drawn just before a
		// label in the same row) still draws before it, not after - see
		// executeFill()'s comment for the general reasoning. Also capture
		// the clip this batch will be drawn under - see m_text_batch_clip's
		// declaration comment for why flushTextBatch() must use this
		// snapshot rather than reading m_current_clip live.
		flushBlitBatch();
		m_text_batch_clip = m_current_clip;
	}

	glyph_uv uv;
	bool was_cached = m_font_atlas.getGlyph(glyph_key, uv);

	if (!was_cached) {
		// Only flush the current batch first if this glyph would actually
		// trigger addGlyph()'s atlas-full reset (which clears m_glyphs and
		// would leave any already-batched-but-undrawn quad's UVs pointing at
		// whatever glyph ends up reoccupying that texture region) - NOT on
		// every cache miss unconditionally. A plain row-advance (the
		// overwhelming majority of additions - the atlas is 2048x2048,
		// rarely actually full) leaves all existing glyphs' data and UVs
		// untouched, so there's nothing to protect against, and flushing
		// here anyway means uploading the atlas's dirty region and drawing
		// with it once per *individual* new glyph instead of batching many
		// new glyphs' worth of atlas changes into one upload+draw at the
		// next real flush point - each of those premature per-glyph flushes
		// measured 4.5-13ms (a texture the GPU is still using getting
		// modified mid-frame forces a pipeline sync), which is what made a
		// screen with many not-yet-cached glyphs (a first-ever open) take
		// seconds instead of a couple hundred milliseconds.
		if (m_font_atlas.wouldOverflow(width, height))
			flushTextBatch();
		m_font_atlas.addGlyph(glyph_key, width, height, data, pitch, uv);
	}

	if (uv.width == 0 || uv.height == 0)
		return true; // empty-space glyph already recorded in the atlas map

	// pos is already an absolute destination-surface pixel position (same
	// rxbase/rybase eTextPara::blit()'s CPU path writes to directly) - not
	// relative to m_current_offset like fill/rectangle/blit's opcode-supplied
	// coordinates are, so unlike executeFill() etc. it must NOT be added
	// again here, or a GPU-handled glyph would land at a different position
	// than a CPU-handled one (border text, say) drawn for the very same
	// eTextPara whenever m_current_offset is non-zero.
	float r = color.r / 255.0f;
	float g = color.g / 255.0f;
	float b = color.b / 255.0f;
	float a = 1.0f - (color.a / 255.0f);

	float x = (float)pos.x();
	float y = (float)pos.y();
	float w = (float)uv.width;
	float h = (float)uv.height;

	// 6 vertices × 8 floats: x, y, u, v, r, g, b, a
	float vertices[48] = {x,	 y, uv.u0, uv.v0, r, g, b, a, x, y + h, uv.u0, uv.v1, r, g, b, a, x + w, y,		uv.u1, uv.v0, r, g, b, a,
						  x + w, y, uv.u1, uv.v0, r, g, b, a, x, y + h, uv.u0, uv.v1, r, g, b, a, x + w, y + h, uv.u1, uv.v1, r, g, b, a};

	m_text_batch_buffer.insert(m_text_batch_buffer.end(), vertices, vertices + 48);

	if (m_text_batch_buffer.size() >= MAX_BATCH_GLYPHS * 48) {
		flushTextBatch();
	}

	return true;
}

void gEGLDC::flushTextBatch() {
	if (m_text_batch_buffer.empty())
		return;
	// m_text_batch_clip, not m_current_clip - see its declaration comment:
	// this batch must be scissored against the clip captured when it
	// started, not whatever the active clip happens to be right now.
	if (m_text_batch_clip.rects.empty()) {
		m_text_batch_buffer.clear();
		return;
	}

	m_text_shader.bind();

	// Text glyphs are real translucent content (anti-aliased coverage *
	// color alpha) - see setAlphaBlendMode()'s comment for why this needs
	// the accumulating ("true" alphaBlend) formula, overriding whatever an
	// earlier, unrelated draw this frame may have left the blend func's
	// alpha factors set to.
	setAlphaBlendMode(true);

	// Bind the atlas pixmap
	gPixmap* atlas_pix = m_font_atlas.getPixmap();
	GLuint tex_id = m_texture_manager.getTexture(atlas_pix);
	glActiveTexture(GL_TEXTURE0);
	glBindTexture(GL_TEXTURE_2D, tex_id);

	if (m_font_atlas.isDirty()) {
		eRect dirty = m_font_atlas.getDirtyRect();

		// GLES 2.0 does not support GL_UNPACK_ROW_LENGTH, so we cannot easily upload
		// an arbitrary sub-rectangle. Instead, we upload full contiguous scanlines
		// for the dirty Y range.
		int start_y = dirty.top();
		int height = dirty.height();
		int stride = atlas_pix->size().width();

		const uint8_t* data = (const uint8_t*)atlas_pix->surface->data;
		data += (start_y * stride);

		glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
		GLenum src_fmt = gles::isGLES3() ? GL_RED : GL_LUMINANCE;
		glTexSubImage2D(GL_TEXTURE_2D, 0, 0, start_y, stride, height, src_fmt, GL_UNSIGNED_BYTE, data);
		glPixelStorei(GL_UNPACK_ALIGNMENT, 4);

		m_font_atlas.clearDirty();
	}

	// Bind the text shader's own VBO + vertex attribute layout (pos_uv +
	// color) before touching GL_ARRAY_BUFFER - without this, whatever another
	// shader (e.g. gShader's 2-float-per-vertex layout from an earlier
	// executeFill/executeRectangle in this same frame) last bound is still
	// active, and this batch's data gets completely misinterpreted.
	m_text_shader.bindVAO();

	gles::uploadDynamicVBO(m_text_batch_buffer.size() * sizeof(float), m_text_batch_buffer.data());

	int vertex_count = m_text_batch_buffer.size() / 8; // 8 floats per vertex

	for (unsigned int i = 0; i < m_text_batch_clip.rects.size(); ++i) {
		setGlScissor(m_text_batch_clip.rects[i]);
		glDrawArrays(GL_TRIANGLES, 0, vertex_count);
	}

	m_text_shader.unbindVAO();

	m_text_batch_buffer.clear();
}

void gEGLDC::clearOverlayArea(const eRect& area) {
	int pw = m_pixmap->size().width();
	int ph = m_pixmap->size().height();
	int left = std::max(0, area.left());
	int top = std::max(0, area.top());
	int right = std::min(pw, area.left() + area.width());
	int bottom = std::min(ph, area.top() + area.height());
	if (right <= left || bottom <= top)
		return;

	// pw*4, not surface->stride: m_pixmap is this backend's own allocation
	// (see the constructor), always tightly packed - same assumption
	// executeClear()'s equivalent erase loop and compositeTextOverlay()'s
	// row_width already make for this same buffer.
	uint8_t* base = (uint8_t*)m_pixmap->surface->data;
	int stride = pw * 4;
	for (int y = top; y < bottom; ++y)
		memset(base + (size_t)y * stride + (size_t)left * 4, 0, (size_t)(right - left) * 4);
}

void gEGLDC::compositeTextOverlay(eRect area, bool trueAlphaBlend) {
	// See executeFill()'s comment for why a pending blit batch must flush
	// first - this also uses m_texture_shader's shared VBO, which a
	// pending batch's data still occupies until drawn. Also flush any
	// pending GPU-atlas text batch left over from an *earlier* renderText/
	// renderPara opcode (this call only runs for the CPU-fallback portion of
	// the *current* one - see m_cpu_overlay_dirty) - otherwise that older,
	// still-undrawn text would end up rendered after this opcode's overlay
	// texture instead of before it.
	flushBlitBatch();
	flushTextBatch();

	// Clamp to the pixmap's actual bounds - a scrolling list widget's
	// per-row offset can legitimately place a row partially or fully
	// outside (e.g. mid-scroll, or a row whose valign correction pushes it
	// off the bottom).
	int pw = m_pixmap->size().width();
	int ph = m_pixmap->size().height();
	int left = std::max(0, area.left());
	int top = std::max(0, area.top());
	int right = std::min(pw, area.left() + area.width());
	int bottom = std::min(ph, area.top() + area.height());
	if (right <= left || bottom <= top)
		return;
	area = eRect(left, top, right - left, bottom - top);

	// Incremental glTexSubImage2D update instead of deleting and recreating
	// a full 1920x1080 texture on every single text/para draw (which was
	// both very slow and, before the use-after-free above was fixed, the
	// apparent source of visible corruption of unrelated content).
	GLuint tex_id = m_pixmap->surface->gl_texture_id;
	if (tex_id == 0) {
		tex_id = m_texture_manager.getTexture(m_pixmap);
	} else {
		glBindTexture(GL_TEXTURE_2D, tex_id);
		int row_width = m_pixmap->size().width();
		const uint8_t* src = (const uint8_t*)m_pixmap->surface->data;
		src += (size_t)area.top() * row_width * 4;
		// No CPU-side R/B swap here (see gtexture_manager.cpp's bpp==32
		// branch for the full explanation): m_pixmap is natively BGRA in
		// memory, and uploading that as-is while telling GL it's GL_RGBA
		// already produces exactly the pre-swapped bytes needed to cancel
		// this render target's own R/B swap on the way to the screen.
		glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
		glTexSubImage2D(GL_TEXTURE_2D, 0, 0, area.top(), row_width, area.height(), GL_RGBA, GL_UNSIGNED_BYTE, src);
	}
	if (tex_id) {
		// m_pixmap is only valid within the text's own bounding area - the
		// rest of that 1920x1080 CPU buffer is stale/uninitialized content
		// from whenever it was last (re)allocated. Scissor the fragment
		// writes down to just the area this opcode actually populated so
		// nothing outside it can be touched.
		setGlScissor(area);
		// Real rendered text/border pixel content normally needs the
		// accumulating ("true" alphaBlend) formula rather than whatever an
		// earlier, unrelated draw this frame may have left the blend func's
		// alpha factors set to - see setAlphaBlendMode()'s comment. A caller
		// erasing content back to transparent (disableSpinner()) instead
		// passes false, so its now-fully-transparent source pixels actually
		// overwrite the destination's alpha instead of leaving whatever
		// opaque content was already there untouched.
		if (trueAlphaBlend)
			setAlphaBlendMode(true);
		else
			glDisable(GL_BLEND);
		m_texture_shader.drawTexture(0, 0, (float)m_width, (float)m_height, tex_id);
		if (!trueAlphaBlend)
			glEnable(GL_BLEND);

		// Record that the overlay now has content here so executeClear()
		// knows to erase-and-recomposite this area before painting a plain
		// background over it later - see the comment there.
		m_text_overlay_region |= gRegion(area);
	}
}

// The Dreambox EGL backend uses m_pixmap only as a CPU staging buffer; it is
// not the displayed framebuffer as it is in the classic FBDC path. The base
// gDC spinner code therefore needs the real GPU background copied into this
// buffer before it saves/restores the spinner area.
void gEGLDC::captureBackgroundIntoPixmap(const eRect& rect) {
	flushBlitBatch();
	flushTextBatch();

	if (!m_pixmap_surface || !m_window_provider->canReadBack())
		return;

	if (!m_pixmap || !m_pixmap->surface || !m_pixmap->surface->data)
		return;

	const int pw = m_pixmap->size().width();
	const int ph = m_pixmap->size().height();
	const int left = std::max(0, rect.left());
	const int top = std::max(0, rect.top());
	const int right = std::min(pw, rect.left() + rect.width());
	const int bottom = std::min(ph, rect.top() + rect.height());
	const int w = right - left;
	const int h = bottom - top;
	if (w <= 0 || h <= 0)
		return;

	glBindFramebuffer(GL_FRAMEBUFFER, m_fbo ? m_fbo : 0);

	std::vector<uint8_t> pixels((size_t)w * (size_t)h * 4U);
	glPixelStorei(GL_PACK_ALIGNMENT, 4);
	const int fb_height = m_fbo ? m_fbo_height : m_surface_height;
	glReadPixels(left, fb_height - top - h, w, h, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
	if (glGetError() != GL_NO_ERROR) {
		eDebug("[gEGLDC] spinner background capture failed");
		return;
	}

	uint8_t* dst_base = (uint8_t*)m_pixmap->surface->data;
	const size_t dst_stride = (size_t)m_pixmap->surface->stride;
	const size_t row_bytes = (size_t)w * 4U;
	for (int row = 0; row < h; ++row) {
		const uint8_t* src_row = pixels.data() + (size_t)(h - 1 - row) * row_bytes;
		uint8_t* dst_row = dst_base + (size_t)(top + row) * dst_stride + (size_t)left * 4U;
#ifdef DREAMNEXTGEN
		// the render target holds true RGBA here, m_pixmap is BGRA in memory
		// and is uploaded through the R/B texture swizzle
		for (size_t i = 0; i < row_bytes; i += 4) {
			dst_row[i] = src_row[i + 2];
			dst_row[i + 1] = src_row[i + 1];
			dst_row[i + 2] = src_row[i];
			dst_row[i + 3] = src_row[i + 3];
		}
#else
		memcpy(dst_row, src_row, row_bytes);
#endif
	}
}

void gEGLDC::enableSpinner() {
	// The Dreambox tree has three resolution-specific spinner rectangles;
	// there is no generic m_spinner_pos member in this backend.
	eRect spinner_pos =
		size().width() == 3840 ? m_spinner_pos_UHD :
		size().width() >= 1920 ? m_spinner_pos_FHD :
		m_spinner_pos_HD;
	captureBackgroundIntoPixmap(spinner_pos);
	gDC::enableSpinner();
	// m_spinner_pos is a screen-absolute rect (the spinner is a global
	// overlay, not part of any widget's offset-relative coordinate space),
	// so unlike renderText/renderPara's area it must NOT have
	// m_current_offset applied here.
	//
	// false, not the default true - see disableSpinner()'s comment. This
	// first frame's m_pixmap content is already the full background+icon
	// composite (gDC::enableSpinner() just built it), not translucent
	// content to layer over whatever the GPU target previously held there,
	// so it needs the same unconditional-overwrite blend disableSpinner()
	// and incrementSpinner() use.
	compositeTextOverlay(spinner_pos, false);
}

void gEGLDC::disableSpinner() {
	// The Dreambox tree has three resolution-specific spinner rectangles;
	// there is no generic m_spinner_pos member in this backend.
	eRect spinner_pos =
		size().width() == 3840 ? m_spinner_pos_UHD :
		size().width() >= 1920 ? m_spinner_pos_FHD :
		m_spinner_pos_HD;
	captureBackgroundIntoPixmap(spinner_pos);
	gDC::disableSpinner();
	// false, not the default true: gDC::disableSpinner() just restored
	// m_spinner_pos back to fully-transparent pixels in m_pixmap, and this
	// needs to actually erase the last spinner frame already baked into the
	// GPU render target, not accumulate on top of it. With the default
	// accumulating blend, a fully-transparent source leaves an opaque
	// destination's alpha unchanged (out.a = src.a + dst.a*(1-src.a), which
	// for src.a=0 is just dst.a) - the icon would stay stuck on screen
	// forever once the animation itself stops (no more enableSpinner()/
	// incrementSpinner() calls to eventually paint over it). false makes
	// this draw's own (transparent) alpha the absolute truth for that
	// region instead, actually punching the hole back through to video.
	compositeTextOverlay(spinner_pos, false);
}

void gEGLDC::incrementSpinner() {
	// The Dreambox tree has three resolution-specific spinner rectangles;
	// there is no generic m_spinner_pos member in this backend.
	eRect spinner_pos =
		size().width() == 3840 ? m_spinner_pos_UHD :
		size().width() >= 1920 ? m_spinner_pos_FHD :
		m_spinner_pos_HD;
	captureBackgroundIntoPixmap(spinner_pos);
	gDC::incrementSpinner();
	// false, not the default true - same reasoning as disableSpinner()
	// above, just mid-animation instead of at the end. gDC::incrementSpinner()
	// already recomposited this whole rect from scratch (background copied
	// in fresh, then this frame's rotated icon alpha-blended on top on the
	// CPU side), so m_pixmap here holds the complete, final pixel content
	// for the region, not translucent content to accumulate over the GPU
	// target's existing pixels. The icon's opaque footprint moves every
	// frame as it rotates; with the default accumulating blend, the pixels
	// it just vacated (now transparent, src.a=0, in this frame's composite)
	// leave the destination's alpha/color untouched (out.a = dst.a for
	// src.a=0), so the previous frame's icon stayed baked into the render
	// target as a trailing ghost for the whole animation. false makes this
	// draw's alpha the absolute truth for the region instead, so the
	// vacated pixels are actually erased back to background every frame.
	compositeTextOverlay(spinner_pos, false);
}

void gEGLDC::exec(const gOpcode* opcode) {
	if (!isInitialized())
		return;

	// a frame is open from its first drawing opcode until its flush: the
	// animation overlay is only presented between frames, never in the middle of one
	m_frame_open = (opcode->opcode != gOpcode::flush && opcode->opcode != gOpcode::flip);
	m_last_op = std::chrono::steady_clock::now();

	switch (opcode->opcode) {
		// fill/fillRegion/rectangle/line/blit are all handled entirely by
		// this backend's own executeXXX() helpers instead of falling through
		// to gDC::exec(opcode) - unlike renderText/renderPara/clear below,
		// which call gDC::exec(opcode) themselves and get its disposal
		// (delete o->parm.X, plus Release() on any refcounted member) for
		// free. These five never did, so their heap-allocated opcode struct
		// (new'd by gPainter's queuing side - see e.g. gPainter::blit() in
		// grc.cpp) was never freed. blit is the severe case (op->pixmap also
		// carries an AddRef() from gPainter::blit() that must be Release()'d
		// - see executeBlit()'s own BlitOpcodeGuard); the rest hold no
		// refcounted resource, so a plain delete here is enough.
		case gOpcode::fill:
			executeFill(opcode);
			delete opcode->parm.fill;
			break;

		case gOpcode::fillRegion:
			executeFillRegion(opcode);
			delete opcode->parm.fillRegion;
			break;

		case gOpcode::rectangle:
			executeRectangle(opcode);
			delete opcode->parm.rectangle;
			break;

		case gOpcode::line:
			executeLine(opcode);
			delete opcode->parm.line;
			break;

		case gOpcode::blit:
			executeBlit(opcode);
			break;

		case gOpcode::renderText: {
			// eTextPara::blit() (lib/gdi/font.cpp) draws most glyphs straight
			// to the GPU via renderGlyph()/the atlas below now, but border
			// text and pre-rendered "image" glyphs (see grc.h's
			// gDC::renderGlyph() comment) still fall back to pure software
			// rasterization directly into dc.getPixmap()'s CPU buffer
			// (gDC::m_pixmap). compositeTextOverlay() uploads that CPU
			// result and composites it onto the real GPU surface, the same
			// way any other pixmap (icons etc.) is drawn via executeBlit() -
			// m_cpu_overlay_dirty (set by onGlyphCpuDrawn()) tracks whether
			// this particular draw actually used that fallback, so a glyph
			// fully handled on the GPU doesn't get compositeTextOverlay()
			// re-painting whatever unrelated old content still sits in
			// m_pixmap at this screen position on top of it.
			//
			// CRITICAL: capture area BEFORE calling gDC::exec(opcode) - its
			// renderText handling (grc.cpp) does "delete o->parm.renderText;"
			// as its very last step. Reading opcode->parm.renderText->area
			// afterward is a use-after-free.
			eRect area = opcode->parm.renderText->area;
			// See executeFill()'s comment: a pending blit batch queued
			// before this text must draw before it, not after.
			flushBlitBatch();
			m_cpu_overlay_dirty = false;

			// Flush any pending text batch from an *earlier*, different
			// renderText/renderPara draw first: a batch only remembers ONE
			// clip (m_text_batch_clip), captured once when it starts - if
			// this text's glyphs got appended to a still-open batch from a
			// prior, differently-positioned text field (e.g. a list row's
			// channel-name field immediately followed by its event-title
			// field, with no clip-changing opcode between them to trigger a
			// flush on its own), they'd wrongly inherit that earlier
			// field's clip instead of this one's own area below.
			flushTextBatch();

			// Narrow the active clip to this text's own declared area for
			// the duration of this draw, exactly like eTextPara::blit()'s
			// CPU path (font.cpp) already does for itself ("clip &=
			// eRect(area...)") - the GPU glyph path (renderGlyph(), via
			// m_text_batch_clip above) has no other way to replicate that,
			// since it never receives `area` itself. Without this,
			// GPU-rendered text was only ever clipped to the surrounding
			// widget/row's clip, letting it overflow past its own column
			// into whatever's drawn next (e.g. EPG title text running into
			// the signal-strength meter column).
			gRegion saved_clip = m_current_clip;
			eRect clip_area = area;
			clip_area.moveBy(m_current_offset);
			m_current_clip = m_current_clip & clip_area;

			if (opcode->parm.renderText->markedpos != -1) {
				eRect clear_area = area;
				clear_area.moveBy(m_current_offset);
				clearOverlayArea(clear_area);
			}

			// Border text (textBColor/textBWidth) always takes the CPU
			// fallback (eTextPara::blit()'s two-pass border+fill technique -
			// see grc.cpp's renderText handling) - pre-clear its area to
			// transparent so whatever's NOT actual glyph/border ink (the
			// padding within this text's own bounding box, or plain stale
			// content left over from an earlier, unrelated draw at these
			// same screen coordinates in this shared staging buffer) doesn't
			// get uploaded and composited as an opaque block - this is what
			// made bordered text render with a solid background instead of
			// staying transparent. Gated on ->border specifically (rather
			// than unconditionally) since it's known up front here, before
			// gDC::exec() runs, and the overwhelming majority of text draws
			// have no border and are fully GPU-rendered - no need to pay for
			// a clear they'll never actually need composited.
			if (opcode->parm.renderText->border) {
				eRect clear_area = area;
				clear_area.moveBy(m_current_offset);
				clearOverlayArea(clear_area);
			}

			gDC::exec(opcode);
			m_current_clip = saved_clip;
			if (m_cpu_overlay_dirty) {
				area.moveBy(m_current_offset);
				compositeTextOverlay(area);
			}
			break;
		}

		case gOpcode::renderPara: {
			// eListboxPythonMultiContent (templated lists - channel/EPG
			// lists etc.) uses gPainter::renderPara() for some entries
			// instead of renderText(), a completely separate opcode that
			// this switch never handled - text rendered through it was
			// correctly software-blitted into m_pixmap but never composited
			// to the GPU surface at all (fell into the default: case),
			// exactly matching "list text missing in templated lists".
			//
			// CRITICAL (same reasoning as renderText above): grc.cpp's
			// renderPara handling calls "textpara->Release()" then
			// "delete o->parm.renderPara" as its last steps, so the area
			// must be captured before gDC::exec(opcode) runs.
			eTextPara* textpara = opcode->parm.renderPara->textpara;
			eRect area = textpara->getArea();
			area.moveBy(opcode->parm.renderPara->offset);
			// See executeFill()'s comment: a pending blit batch queued
			// before this text must draw before it, not after.
			flushBlitBatch();
			m_cpu_overlay_dirty = false;

			// See the renderText case above for why this flush and the
			// clip narrowing below are both needed.
			flushTextBatch();
			gRegion saved_clip = m_current_clip;
			eRect clip_area = area;
			clip_area.moveBy(m_current_offset);
			m_current_clip = m_current_clip & clip_area;

			// Same reasoning as renderText's ->border pre-clear above, for a
			// different trigger: GS_INVERT (a marked/selected character, e.g.
			// ConfigText's select-all-on-focus state) forces its glyph through
			// the CPU fallback (font.cpp skips offering it to renderGlyph() -
			// invert isn't a flat color renderGlyph() can express), so this
			// call will end up compositeTextOverlay()-ing the CPU buffer over
			// this WHOLE area, not just that one glyph's cell. Without
			// clearing first, every position outside that one glyph is
			// whatever's stale in this shared staging buffer from an earlier,
			// unrelated draw - compositing that over an otherwise fully
			// GPU-batched string (every other glyph here has no reason to take
			// the CPU path) erased the batch-rendered text underneath it
			// instead of leaving it alone. Checked upfront, before gDC::exec()
			// runs, same as ->border - most renderPara calls have no inverted
			// glyph and skip this entirely.
			bool has_invert_glyph = false;
			for (int g = 0; g < textpara->size(); ++g) {
				if (textpara->getGlyphFlags(g) & GS_INVERT) {
					has_invert_glyph = true;
					break;
				}
			}
			if (has_invert_glyph) {
				eRect clear_area = area;
				clear_area.moveBy(m_current_offset);
				clearOverlayArea(clear_area);
			}

			gDC::exec(opcode);
			m_current_clip = saved_clip;
			if (m_cpu_overlay_dirty) {
				area.moveBy(m_current_offset);
				compositeTextOverlay(area);
			}
			break;
		}

		case gOpcode::setResolution:
			applyResolution(
				opcode->parm.setResolution->xres,
				opcode->parm.setResolution->yres,
				opcode->parm.setResolution->bpp);
			delete opcode->parm.setResolution;
			break;

		case gOpcode::clear:
			executeClear(opcode);
			gDC::exec(opcode);
			break;

		case gOpcode::flush:
			// This, not gOpcode::flip, is the real "end of frame" signal for
			// this system: eWidgetDesktop runs in cmImmediate composition
			// mode (see eWidgetDesktop::paint()'s cmImmediate branch, and
			// note cmBuffered's own redrawComposition() call is literally
			// commented out) - cmImmediate's paint() calls gPainter::flush()
			// (-> gOpcode::flush), never gPainter::flip(). The comment that
			// used to be on the flip case below ("gPainter::flip() already
			// submits this opcode at the end of every frame") was simply
			// wrong for this composition mode: flip() was being called from
			// an opcode that never fires during normal UI navigation, so our
			// present/resolve step (-> presentPixmap()/eglSwapBuffers()) was
			// never actually running on a real frame boundary at all -
			// confirmed by a ground-truth debug draw hooked into flip() that
			// never once fired despite extensive navigation. Content still
			// rendered because the GPU/driver eventually flushes its tile
			// buffer on its own with no explicit sync point, which likely
			// also explains earlier slowness/latency symptoms.
			//
			// processDeletions() moved here too: it used to run at the top
			// of exec() for every single opcode, taking a mutex lock just
			// to check for pending texture frees even though a list row's
			// worth of opcodes (5-10 of them) all belong to the same frame
			// - freeing a texture a few opcodes later than the very next
			// one after its pixmap died is harmless, so this only needs to
			// happen once per real frame boundary, same as flip() itself.
			m_texture_manager.processDeletions();
			flushBlitBatch();
			flushTextBatch();
			if (m_anim_pending)
				animRun();
			flip();
			gDC::exec(opcode);
			break;

		case gOpcode::flip:
			m_texture_manager.processDeletions();
			flushBlitBatch();
			flushTextBatch();
			flip();
			gDC::exec(opcode);
			break;

		case gOpcode::sendShow:
		case gOpcode::sendHide: {
			const bool show = (opcode->opcode == gOpcode::sendShow);
			const eRect rect(opcode->parm.setShowHideInfo->point, opcode->parm.setShowHideInfo->size);
			const int spec_id = opcode->parm.setShowHideInfo->anim_id;
			delete opcode->parm.setShowHideInfo;
			m_anim_layer_valid = false;
			animAbort();
			AnimSpec spec;
			{
				std::lock_guard<std::mutex> lock(s_anim_mutex);
				spec = s_anim_spec;
				for (size_t i = 0; i < s_anim_history.size(); ++i) {
					if (s_anim_history[i].id == spec_id) {
						spec = s_anim_history[i];
						break;
					}
				}
				for (size_t i = 0; i < s_anim_profiles.size(); ++i) {
					if (s_anim_profiles[i].id == spec_id) {
						spec = s_anim_profiles[i];
						break;
					}
				}
			}
			// a window shown in the same frame replaces a pending hide, so the new
			// window animates in over the old one instead of the old one animating
			// out over the already drawn new one
			if (show && m_anim_pending && !m_anim_show)
				m_anim_pending = false;
			const eRect clipped = rect & eRect(0, 0, m_fbo_width, m_fbo_height);
			if (spec.valid && !m_anim_pending && clipped.width() > 0 && clipped.height() > 0) {
				flushBlitBatch();
				flushTextBatch();
				const eRect region = animRegion(spec, clipped);
				if (animCaptureBlit(m_anim_tex_before, m_anim_fbo_before, region)) {
					m_anim_pending = true;
					m_anim_show = show;
					m_anim_rect = clipped;
					m_anim_region = region;
					m_anim_active = spec;
				}
			}
			break;
		}

		case gOpcode::beginLayer:
			animBeginLayer();
			break;

		case gOpcode::endLayer:
			animEndLayer();
			break;

		case gOpcode::beginFade: {
			const eRect rect(opcode->parm.setShowHideInfo->point, opcode->parm.setShowHideInfo->size);
			delete opcode->parm.setShowHideInfo;
			const int ms = g_widget_fade_ms;
			if (ms > 0)
				fadeBegin(rect, (float)ms / 1000.0f);
			break;
		}
		case gOpcode::setOffset:
		case gOpcode::setClip:
		case gOpcode::addClip:
		case gOpcode::popClip:
		case gOpcode::setBackgroundColor:
		case gOpcode::setForegroundColor:
		case gOpcode::setBackgroundColorRGB:
		case gOpcode::setForegroundColorRGB:
		case gOpcode::setGradient:
		case gOpcode::setRadius:
		case gOpcode::setBorder:
			// State-only opcodes: queued quads already carry absolute coordinates, the blit
			// batch compares its own clip and every renderText/renderPara flushes the text
			// batch itself, so flushing here only breaks batching into one draw call per op.
			gDC::exec(opcode);
			break;

		default:
			// Unknown to this backend's own opcode handlers - flush any
			// pending batch first in case it draws something (e.g. a
			// monoBlit/blitScale variant), same reasoning as executeFill()'s
			// comment above.
			flushBlitBatch();
			flushTextBatch();
			gDC::exec(opcode);
			break;
	}

	// Removed: presenting (glFinish()/resolve) after every single opcode
	// instead of once per real frame boundary is architecturally wrong for a
	// tile-based deferred GPU (V3D) - it forces a premature resolve mid-frame
	// for every tiny draw call, which is both very slow (matches the "list
	// builds up slowly" symptom) and a plausible cause of the partial/
	// corrupted content seen across multiple unrelated elements (z-order-like
	// symptoms, missing scrollbar/icon content) once real work started
	// happening on the correct thread. gOpcode::flip (handled above, and
	// submitted by gPainter::flip() at the end of every real frame) is the
	// correct, single place this should happen.
}

gEGLDC* gEGLDC::s_instance = nullptr;
std::atomic<int> gEGLDC::s_anim_current(0);
std::atomic<int> gEGLDC::s_anim_speed(20);
std::atomic<int> gEGLDC::s_anim_listbox(0);
std::mutex gEGLDC::s_anim_mutex;
gEGLDC::AnimSpec gEGLDC::s_anim_spec;
int gEGLDC::s_anim_counter = 0;
std::vector<gEGLDC::AnimSpec> gEGLDC::s_anim_history;
std::vector<gEGLDC::AnimSpec> gEGLDC::s_anim_profiles;

bool gEGLDC::parseAnimationSpec(const char *spec, AnimSpec &s) {
	if (spec && *spec) {
		std::istringstream in(spec);
		float duration = 0.0f;
		in >> duration >> s.base_type >> s.base_factor;
		for (int i = 0; i < 6; ++i)
			in >> s.p[i].on >> s.p[i].a >> s.p[i].b >> s.p[i].ax >> s.p[i].ay >> s.p[i].centered >> s.p[i].type >> s.p[i].factor;
		if (!in.fail() && duration > 0.0f) {
			s.duration = duration;
			s.valid = true;
		}
	}
	return s.valid;
}

// Registers a spec that a single window can select (eWindow::setAnimationId). The
// returned id stays valid; it is not pushed out by changes of the global animation.
int gEGLDC::registerAnimationSpec(const char *spec) {
	AnimSpec s;
	if (!parseAnimationSpec(spec, s))
		return 0;
	std::lock_guard<std::mutex> lock(s_anim_mutex);
	s.id = ++s_anim_counter;
	s_anim_profiles.push_back(s);
	return s.id;
}

void gEGLDC::setAnimationSpec(const char *spec) {
	AnimSpec s;
	parseAnimationSpec(spec, s);
	{
		std::lock_guard<std::mutex> lock(s_anim_mutex);
		s.id = ++s_anim_counter;
		s_anim_spec = s;
		s_anim_history.push_back(s);
		if (s_anim_history.size() > 16)
			s_anim_history.erase(s_anim_history.begin());
	}
	s_anim_current = s.valid ? 1 : 0;
	g_window_animation_current = s.valid ? 1 : 0;
	g_window_animation_id = s.id;
}

// gDC::getRGB() resolves indexed gColor values through m_pixmap's clut.
// The EGL staging pixmap is 32bpp but still serves legacy painters that use
// setPalette() and then draw by colour index, so give it the same 256-entry
// palette contract used by the framebuffer backend.
static void allocStagingPalette(gPixmap* pixmap) {
	if (!pixmap || !pixmap->surface || pixmap->surface->clut.data)
		return;
	pixmap->surface->clut.colors = 256;
	pixmap->surface->clut.start = 0;
	pixmap->surface->clut.data = new gRGB[256];
	memset(static_cast<void*>(pixmap->surface->clut.data), 0, sizeof(gRGB) * 256);
}

gEGLDC::gEGLDC(INativeWindowProvider* window_provider, int width, int height) : gMainDC() {
	s_instance = this;
	int xres = width, yres = height, bpp = 32;

	if (!window_provider) {
		if (fbClass::getInstance()) {
			fbClass::getInstance()->getMode(xres, yres, bpp);
		}
		width = xres;
		height = yres;
#ifdef DREAMNEXTGEN
		window_provider = new AmlogicWindowProvider(width, height);
#endif
	}

	m_window_provider = window_provider;
	m_width = width;
	m_height = height;
	m_surface_width = width;
	m_surface_height = height;
	m_native_width = width;
	m_native_height = height;
	m_gles_version = 0;
	m_egl_display = EGL_NO_DISPLAY;
	for (int i = 0; i < MAX_EGL_SURFACES; ++i)
		m_egl_surfaces[i] = EGL_NO_SURFACE;
	m_page_count = 1;
	m_render_page = 0;
	m_pixmap_surface = false;
	m_egl_context = EGL_NO_CONTEXT;
	m_cpu_overlay_dirty = false;
	m_fbo = 0;
	m_fbo_texture = 0;
	m_fbo_width = 0;
	m_fbo_height = 0;

	// accelNever: this pixmap is a plain CPU-side staging buffer for text
	// compositing (see gOpcode::renderText handling below) that we
	// repeatedly glTexSubImage2D() into - it must never get a physical/ION
	// accelerated buffer, or createTextureFromPixmap() takes the DMA-BUF
	// import path (DRM_FORMAT_ARGB8888) on first use instead of a plain
	// glTexImage2D (GL_BGRA_EXT) texture, and our later glTexSubImage2D
	// calls (which assume the latter) operate on the wrong kind of texture
	// object entirely - a very likely source of the wrong colors seen.
	m_pixmap = new gPixmap(eSize(width, height), 32, gPixmap::accelNever);
	if (m_pixmap && m_pixmap->surface && m_pixmap->surface->data)
		memset(m_pixmap->surface->data, 0, m_pixmap->surface->stride * height);
	// Keep the staging surface compatible with palette-index based legacy
	// drawing paths even though its pixel storage is 32bpp.
	allocStagingPalette(m_pixmap);
}

gEGLDC::~gEGLDC() {
	cleanupEGL();
	// gEGLDCAutoInit::initNow() (egl_init.cpp) transfers ownership of the
	// provider it constructs to us via the constructor below - nothing else
	// ever deletes it, so without this DreamboxWindowProvider::cleanup()
	// (correctly wired to its own destructor) never actually runs, and the
	// provider itself leaks for the life of the process.
	delete m_window_provider;
	m_window_provider = nullptr;
	if (s_instance == this)
		s_instance = nullptr;
}

void gEGLDC::cleanupEGL() {
	destroyFBO();
	if (m_egl_display != EGL_NO_DISPLAY) {
		// Free every shader's GL objects (program/VBO/VAO) HERE, while this
		// thread's context is still current, rather than leaving it to
		// their destructors: those run later as part of gEGLDC's own
		// member teardown, invoked from ~gEGLDC() on a completely different
		// thread (eInit's teardown, on the main thread - see this
		// function's own declaration comment) *after* the context this
		// function is about to destroy is already gone. A glDelete* call
		// with no current context at all on that thread is exactly what
		// was crashing the driver on shutdown even after moving the EGL
		// context teardown itself to the correct thread - freeing them
		// here first closes that gap. Each destroy() is safe to call again
		// later (idempotent), so the destructors calling it a second time
		// as a fallback is harmless.
#ifdef DREAMNEXTGEN
		// leave a transparent framebuffer behind so the restart does not show the last frame's memory
		if (m_page_count == 1 && m_egl_surfaces[0] != EGL_NO_SURFACE) {
			glBindFramebuffer(GL_FRAMEBUFFER, 0);
			glClearColor(0, 0, 0, 0);
			glClear(GL_COLOR_BUFFER_BIT);
			eglSwapBuffers(m_egl_display, m_egl_surfaces[0]);
			glClear(GL_COLOR_BUFFER_BIT);
			eglSwapBuffers(m_egl_display, m_egl_surfaces[0]);
		}
#endif
		m_basic_shader.destroy();
		m_advanced_shader.destroy();
		m_texture_shader.destroy();
		m_text_shader.destroy();

		glFinish();
		eglMakeCurrent(m_egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
		if (m_egl_context != EGL_NO_CONTEXT) {
			eglDestroyContext(m_egl_display, m_egl_context);
		}
		// libvc5dream's default window surface aborts the process when it is destroyed;
		// in window mode only release the context and the display, not the surface itself
		if (m_pixmap_surface) {
			for (int i = 0; i < MAX_EGL_SURFACES; ++i) {
				if (m_egl_surfaces[i] != EGL_NO_SURFACE) {
					eglDestroySurface(m_egl_display, m_egl_surfaces[i]);
				}
			}
		}
		eglTerminate(m_egl_display);
		eglReleaseThread();
	}
	m_egl_display = EGL_NO_DISPLAY;
	for (int i = 0; i < MAX_EGL_SURFACES; ++i)
		m_egl_surfaces[i] = EGL_NO_SURFACE;
	m_page_count = 1;
	m_render_page = 0;
	m_pixmap_surface = false;
	m_egl_context = EGL_NO_CONTEXT;
	m_gles_version = 0;
	gles::version = 0;
}

bool gEGLDC::recreateEGLSurfaces(int xres, int yres)
{
	if (!isInitialized())
		return false;

	if (!eglMakeCurrent(m_egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT))
	{
		eDebug("[EGLDC] eglMakeCurrent(NO_SURFACE) failed: 0x%x", eglGetError());
		return false;
	}

	for (int i = 0; i < MAX_EGL_SURFACES; ++i)
	{
		if (m_egl_surfaces[i] != EGL_NO_SURFACE)
		{
			eglDestroySurface(m_egl_display, m_egl_surfaces[i]);
			m_egl_surfaces[i] = EGL_NO_SURFACE;
		}
	}

	if (!m_window_provider->init(xres, yres))
	{
		eDebug("[EGLDC] window provider reinit failed for %dx%d", xres, yres);
		return false;
	}

	bool pixmap_mode = m_pixmap_surface;

	if (pixmap_mode)
	{
		PFNEGLCREATEPLATFORMPIXMAPSURFACEEXTPROC eglCreatePlatformPixmapSurfaceEXT = getCreatePlatformPixmapSurface();

		if (!eglCreatePlatformPixmapSurfaceEXT)
		{
			eDebug("[EGLDC] eglCreatePlatformPixmapSurfaceEXT not available");
			return false;
		}

		m_page_count = std::max(1, std::min(m_window_provider->getPageCount(), MAX_EGL_SURFACES));

		for (int i = 0; i < m_page_count; ++i)
		{
			void *native_pixmap = m_window_provider->getNativePixmap(i);

			m_egl_surfaces[i] = eglCreatePlatformPixmapSurfaceEXT(
				m_egl_display,
				m_egl_config,
				native_pixmap,
				nullptr);

			if (m_egl_surfaces[i] == EGL_NO_SURFACE)
			{
				eDebug("[EGLDC] eglCreatePlatformPixmapSurfaceEXT failed for page %d: 0x%x", i, eglGetError());

				for (int j = 0; j < i; ++j)
				{
					eglDestroySurface(m_egl_display, m_egl_surfaces[j]);
					m_egl_surfaces[j] = EGL_NO_SURFACE;
				}

				return false;
			}
		}
	}
	else
	{
		m_page_count = 1;

		EGLNativeWindowType native_window = m_window_provider->getNativeWindow();

		m_egl_surfaces[0] = eglCreateWindowSurface(
			m_egl_display,
			m_egl_config,
			native_window,
			nullptr);

		if (m_egl_surfaces[0] == EGL_NO_SURFACE)
		{
			eDebug("[EGLDC] eglCreateWindowSurface failed: 0x%x", eglGetError());
			return false;
		}
	}

	m_render_page = (m_page_count > 1) ? 1 : 0;

	if (!eglMakeCurrent(
		m_egl_display,
		m_egl_surfaces[m_render_page],
		m_egl_surfaces[m_render_page],
		m_egl_context))
	{
		eDebug("[EGLDC] eglMakeCurrent(new surface) failed: 0x%x", eglGetError());

		for (int i = 0; i < m_page_count; ++i)
		{
			if (m_egl_surfaces[i] != EGL_NO_SURFACE)
			{
				eglDestroySurface(m_egl_display, m_egl_surfaces[i]);
				m_egl_surfaces[i] = EGL_NO_SURFACE;
			}
		}

		return false;
	}

	return true;
}

void gEGLDC::applyResolution(int xres, int yres, int bpp)
{
	if (m_width == xres && m_height == yres && m_fbo)
		return;

	flushBlitBatch();
	flushTextBatch();

	glFinish();

	// Sizes the hardware can scan out get the real framebuffer mode (the hardware
	// scaler stretches it); bigger ones (WQHD skins) stay on the native mode and are
	// scaled down by the FBO blit in flip().
	const bool fits = xres <= m_native_width && yres <= m_native_height;
	const int target_w = fits ? xres : m_native_width;
	const int target_h = fits ? yres : m_native_height;
	// window mode (libvc5dream default surface): the surface cannot be destroyed and re-created without the
	// driver aborting, so keep it as it is - the present pass scales the FBO to it
	if (m_pixmap_surface && (target_w != m_surface_width || target_h != m_surface_height))
	{
		destroyFBO();
		if (recreateEGLSurfaces(target_w, target_h))
		{
			m_surface_width = target_w;
			m_surface_height = target_h;
		}
		else
		{
			eDebug("[EGLDC] mode change to %dx%d failed, restoring %dx%d", target_w, target_h, m_surface_width, m_surface_height);
			recreateEGLSurfaces(m_surface_width, m_surface_height);
		}
	}

	m_width = xres;
	m_height = yres;

	m_pixmap = new gPixmap(eSize(xres, yres), bpp, gPixmap::accelNever);
	if (m_pixmap && m_pixmap->surface && m_pixmap->surface->data)
		memset(m_pixmap->surface->data, 0, m_pixmap->surface->stride * yres);
	// Keep the staging surface compatible with palette-index based legacy
	// drawing paths after a resolution change recreates the backing pixmap.
	allocStagingPalette(m_pixmap);
	m_text_overlay_region = gRegion();

	m_current_offset = ePoint(0, 0);
	m_current_clip = gRegion(eRect(ePoint(0, 0), eSize(m_width, m_height)));
	m_clip_stack = std::stack<gRegion>();

	if (!createFBO(m_width, m_height)) {
		eDebug("[gEGLDC] FBO failed, direct render");
	}

	if (m_fbo) {
		glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
		glViewport(0, 0, m_fbo_width, m_fbo_height);
		glScissor(0, 0, m_fbo_width, m_fbo_height);
	} else {
		glBindFramebuffer(GL_FRAMEBUFFER, 0);
		glViewport(0, 0, m_surface_width, m_surface_height);
		glScissor(0, 0, m_surface_width, m_surface_height);
	}

	m_basic_shader.setResolution((float)m_width, (float)m_height);
	m_advanced_shader.setResolution((float)m_width, (float)m_height);
	m_texture_shader.setResolution((float)m_width, (float)m_height);
	m_text_shader.setResolution((float)m_width, (float)m_height);

	eDebug("[EGLDC] resolution applied %dx%d (surface %dx%d, fbo=%d)",
		m_width, m_height, m_surface_width, m_surface_height, m_fbo ? 1 : 0);
}

void gEGLDC::setResolution(int xres, int yres, int bpp)
{
	if (m_width == xres && m_height == yres)
		return;

	gRC *grc = gRC::getInstance();
	if (!grc)
		return;

	gOpcode o;
	o.opcode = gOpcode::setResolution;
	ePtr<gDC> dc = this;
	o.dc = dc.grabRef();
	o.parm.setResolution = new gOpcode::para::psetResolution;
	o.parm.setResolution->xres = xres;
	o.parm.setResolution->yres = yres;
	o.parm.setResolution->bpp = bpp;

	grc->submit(o);
}

bool gEGLDC::gpuCopyPageContent(int from, int to) {
#ifdef HAVE_GLES3
	if (!gles::isGLES3())
		return false;

	// Asymmetric draw/read: glBlitFramebuffer() below copies from whatever
	// is bound as GL_READ_FRAMEBUFFER (framebuffer 0 of the *read* surface)
	// into GL_DRAW_FRAMEBUFFER (framebuffer 0 of the *draw* surface) - EGL
	// supports different draw and read surfaces for exactly this kind of
	// surface-to-surface copy.
	if (!eglMakeCurrent(m_egl_display, m_egl_surfaces[to], m_egl_surfaces[from], m_egl_context)) {
		eDebug("[gEGLDC] eglMakeCurrent (draw=%d read=%d) failed for GPU copy-forward: 0x%x", to, from, eglGetError());
		return false;
	}

	// glBlitFramebuffer() is subject to the scissor test like any other
	// draw, and GL_SCISSOR_TEST is left permanently enabled (see initEGL())
	// with whatever rect the last opcode drawn set - reset it to the full
	// surface first or this copy would silently only cover a leftover
	// unrelated widget's clip rect instead of the whole page.
	glScissor(0, 0, m_surface_width, m_surface_height);
	glBlitFramebuffer(0, 0, m_surface_width, m_surface_height, 0, 0, m_surface_width, m_surface_height, GL_COLOR_BUFFER_BIT, GL_NEAREST);
	return true;
#else
	(void)from;
	(void)to;
	return false;
#endif
}

int gEGLDC::islocked() const {
	fbClass* fb = fbClass::getInstance();
	return fb ? fb->islocked() : 0;
}

static float animInterp(int type, float factor, float t) {
	t = std::max(0.0f, std::min(1.0f, t));
	switch (type) {
		case 1: // accelerate
			return powf(t, 2.0f * factor);
		case 2: // decelerate
			return 1.0f - powf(1.0f - t, 2.0f * factor);
		case 3: { // overshoot
			const float s = t - 1.0f;
			return s * s * ((factor + 1.0f) * s + factor) + 1.0f;
		}
		case 4: { // bounce
			auto bounce = [](float x) { return x * x * 8.0f; };
			t *= 1.1226f;
			if (t < 0.3535f)
				return bounce(t);
			if (t < 0.7408f)
				return bounce(t - 0.54719f) + 0.7f;
			if (t < 0.9644f)
				return bounce(t - 0.8526f) + 0.9f;
			return bounce(t - 1.0435f) + 0.95f;
		}
		default:
			return t;
	}
}

bool gEGLDC::animCapture(GLuint &tex, const eRect &r) {
	if (!m_fbo || m_fbo_width <= 0 || m_fbo_height <= 0)
		return false;
	const eRect c = r & eRect(0, 0, m_fbo_width, m_fbo_height);
	if (c.width() <= 0 || c.height() <= 0)
		return false;
	if (!tex) {
		glGenTextures(1, &tex);
		glBindTexture(GL_TEXTURE_2D, tex);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, m_fbo_width, m_fbo_height, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	}
	glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
	glBindTexture(GL_TEXTURE_2D, tex);
	const int gy = m_fbo_height - (c.y() + c.height());
	glCopyTexSubImage2D(GL_TEXTURE_2D, 0, c.x(), gy, c.x(), gy, c.width(), c.height());
	return true;
}

void gEGLDC::animBeginLayer() {
	flushBlitBatch();
	flushTextBatch();
	m_anim_running = false;
	m_anim_layer_valid = false;
	m_anim_in_layer = false;
	if (!m_fbo || m_fbo_width <= 0 || m_fbo_height <= 0)
		return;
	if (!m_anim_fbo_layer) {
		glGenTextures(1, &m_anim_tex_layer);
		glBindTexture(GL_TEXTURE_2D, m_anim_tex_layer);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, m_fbo_width, m_fbo_height, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
		glGenFramebuffers(1, &m_anim_fbo_layer);
		glBindFramebuffer(GL_FRAMEBUFFER, m_anim_fbo_layer);
		glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, m_anim_tex_layer, 0);
		if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
			eDebug("[gEGLDC] animation layer FBO incomplete");
			glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
			glDeleteFramebuffers(1, &m_anim_fbo_layer);
			glDeleteTextures(1, &m_anim_tex_layer);
			m_anim_fbo_layer = 0;
			m_anim_tex_layer = 0;
			return;
		}
	}
	glBindFramebuffer(GL_FRAMEBUFFER, m_anim_fbo_layer);
	glDisable(GL_SCISSOR_TEST);
	glClearColor(0, 0, 0, 0);
	glClear(GL_COLOR_BUFFER_BIT);
	glEnable(GL_SCISSOR_TEST);
	m_anim_in_layer = true;
}

void gEGLDC::animEndLayer() {
	flushBlitBatch();
	flushTextBatch();
	if (m_anim_in_layer) {
		m_anim_in_layer = false;
		m_anim_layer_valid = true;
	}
	if (m_fbo)
		glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
}

void gEGLDC::animState(const AnimSpec &s, bool show, const eRect &r, float t, float &alpha, float &x, float &y, float &w, float &h) const {
	const float fx = (float)r.x(), fy = (float)r.y();
	const float fw = (float)r.width(), fh = (float)r.height();
	const float W = (float)m_fbo_width, H = (float)m_fbo_height;

	auto progress = [&](const AnimProp &p) {
		const int type = p.type >= 0 ? p.type : s.base_type;
		const float factor = p.type >= 0 ? p.factor : s.base_factor;
		return animInterp(type, factor, t);
	};
	auto lerp = [](float a, float b, float p) { return a + (b - a) * p; };

	alpha = 1.0f;
	x = fx;
	y = fy;
	w = fw;
	h = fh;

	// alpha: [0] show, [1] hide
	{
		const AnimProp &sh = s.p[0], &hd = s.p[1];
		if (show) {
			if (sh.on)
				alpha = lerp(sh.a, 1.0f, progress(sh));
		} else if (hd.on) {
			alpha = lerp(1.0f, hd.a, progress(hd));
		} else if (sh.on) {
			alpha = lerp(sh.a, 1.0f, 1.0f - progress(sh));
		}
	}

	// position: [2] show, [3] hide
	{
		const AnimProp &sh = s.p[2], &hd = s.p[3];
		const AnimProp *a = nullptr;
		float p = 0.0f;
		bool toTarget = false;
		if (show) {
			if (sh.on) { a = &sh; p = progress(sh); }
		} else if (hd.on) {
			a = &hd; p = progress(hd); toTarget = true;
		} else if (sh.on) {
			a = &sh; p = 1.0f - progress(sh);
		}
		if (a) {
			if (a->ax) {
				const float v = a->a * W;
				x = fx + (toTarget ? lerp(0.0f, v, p) : lerp(v, 0.0f, p));
			}
			if (a->ay) {
				const float v = a->a * H;
				y = fy + (toTarget ? lerp(0.0f, v, p) : lerp(v, 0.0f, p));
			}
		}
	}

	// size: [4] show, [5] hide
	{
		const AnimProp &sh = s.p[4], &hd = s.p[5];
		const AnimProp *a = nullptr;
		float p = 0.0f;
		bool toTarget = false;
		if (show) {
			if (sh.on) { a = &sh; p = progress(sh); }
		} else if (hd.on) {
			a = &hd; p = progress(hd); toTarget = true;
		} else if (sh.on) {
			a = &sh; p = 1.0f - progress(sh);
		}
		if (a) {
			if (a->ax)
				w = toTarget ? lerp(fw, a->a, p) : lerp(a->a, fw, p);
			if (a->ay)
				h = toTarget ? lerp(fh, a->b, p) : lerp(a->b, fh, p);
			if (a->centered) {
				x += (fw - w) / 2.0f;
				y += (fh - h) / 2.0f;
			}
		}
	}
}

eRect gEGLDC::animRegion(const AnimSpec &s, const eRect &r) const {
	int x0 = r.x(), y0 = r.y();
	int x1 = r.x() + r.width(), y1 = r.y() + r.height();
	for (int show = 0; show < 2; ++show) {
		for (int i = 0; i <= 8; ++i) {
			float alpha, x, y, w, h;
			animState(s, show != 0, r, (float)i / 8.0f, alpha, x, y, w, h);
			x0 = std::min(x0, (int)floorf(x));
			y0 = std::min(y0, (int)floorf(y));
			x1 = std::max(x1, (int)ceilf(x + w));
			y1 = std::max(y1, (int)ceilf(y + h));
		}
	}
	return eRect(x0, y0, x1 - x0, y1 - y0) & eRect(0, 0, m_fbo_width, m_fbo_height);
}

void gEGLDC::animDrawFrame(float alpha, float x, float y, float w, float h, GLuint bg, GLuint layer, const eRect &region, const eRect &r) {
	const float W = (float)m_fbo_width;
	const float H = (float)m_fbo_height;

	// The captured textures are copies of the FBO, whose row 0 is the bottom
	// of the screen, so the v coordinate runs opposite to the screen y.
	auto quad = [&](float *d, float dx, float dy, float dw, float dh, float sx, float sy, float sw, float sh) {
		const float u0 = sx / W, u1 = (sx + sw) / W;
		const float v0 = 1.0f - sy / H, v1 = 1.0f - (sy + sh) / H;
		const float q[24] = {
			dx, dy, u0, v0,
			dx + dw, dy, u1, v0,
			dx, dy + dh, u0, v1,
			dx + dw, dy, u1, v0,
			dx + dw, dy + dh, u1, v1,
			dx, dy + dh, u0, v1
		};
		memcpy(d, q, sizeof(q));
	};

	// background: the whole animated region, copied without blending
	glDisable(GL_BLEND);
	{
		float bgq[24];
		const float rx = (float)region.x(), ry = (float)region.y();
		const float rw = (float)region.width(), rh = (float)region.height();
		quad(bgq, rx, ry, rw, rh, rx, ry, rw, rh);
		m_texture_shader.drawBatch(bgq, 6, bg, 1.0f);
	}

	// moving layer: the window alone, scaled and moved to its animated rectangle
	if (w > 0.5f && h > 0.5f && alpha > 0.0f) {
		float lq[24];
		quad(lq, x, y, w, h, (float)r.x(), (float)r.y(), (float)r.width(), (float)r.height());
		glEnable(GL_BLEND);
		setAlphaBlendMode(true);
		m_texture_shader.drawBatch(lq, 6, layer, std::min(1.0f, alpha));
	}
}

void gEGLDC::animRun() {
	m_anim_pending = false;
	animAbort();

	if (!m_anim_active.valid || m_anim_rect.width() <= 0 || m_anim_rect.height() <= 0 || !m_anim_tex_before || !m_fbo_texture)
		return;

	// show: the saved screen is the background and the window is the live
	// framebuffer; hide: the live framebuffer is the background and the saved
	// screen (still holding the window) is the moving layer. Sampling the live
	// framebuffer means no second screen copy is needed and the window content
	// keeps updating while it animates.
	m_anim_run_bg = m_anim_show ? m_anim_tex_before : m_fbo_texture;
	m_anim_run_layer = m_anim_show ? m_fbo_texture : m_anim_tex_before;
	m_anim_layer_valid = false;

	m_anim_t0 = std::chrono::steady_clock::now();
	m_anim_running = true;
}

void gEGLDC::animAbort() {
	// an overlay frame may be on screen: one more clean frame has to be presented
	if (m_anim_running)
		m_anim_clean_pending = true;
	m_anim_running = false;
	fadeClear();
}

bool gEGLDC::animCaptureBlit(GLuint &tex, GLuint &fbo, const eRect &r) {
	if (!m_fbo || m_fbo_width <= 0 || m_fbo_height <= 0)
		return false;
	const eRect c = r & eRect(0, 0, m_fbo_width, m_fbo_height);
	if (c.width() <= 0 || c.height() <= 0)
		return false;
#ifdef HAVE_GLES3
	if (!gles::isGLES3())
		return animCapture(tex, r);
	if (!fbo) {
		if (!tex) {
			glGenTextures(1, &tex);
			glBindTexture(GL_TEXTURE_2D, tex);
			glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, m_fbo_width, m_fbo_height, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
			glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
			glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
			glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
			glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
		}
		glGenFramebuffers(1, &fbo);
		glBindFramebuffer(GL_FRAMEBUFFER, fbo);
		glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
		if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
			eDebug("[gEGLDC] animation capture FBO incomplete, using texture copy");
			glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
			glDeleteFramebuffers(1, &fbo);
			fbo = 0;
			return animCapture(tex, r);
		}
	}
	// GPU side copy of the region (the old glCopyTexSubImage2D() path stalled on
	// large regions, i.e. on full screen windows of graphic heavy skins)
	const int gy = m_fbo_height - (c.y() + c.height());
	glBindFramebuffer(GL_READ_FRAMEBUFFER, m_fbo);
	glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fbo);
	glDisable(GL_SCISSOR_TEST);
	glBlitFramebuffer(c.x(), gy, c.x() + c.width(), gy + c.height(),
	                  c.x(), gy, c.x() + c.width(), gy + c.height(),
	                  GL_COLOR_BUFFER_BIT, GL_NEAREST);
	glEnable(GL_SCISSOR_TEST);
	glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
	return true;
#else
	return animCapture(tex, r);
#endif
}

void gEGLDC::overlayScissor(const eRect &rect) {
	const float xs = (float)m_surface_width / (float)m_fbo_width;
	const float ys = (float)m_surface_height / (float)m_fbo_height;
	const int x0 = (int)floorf(rect.x() * xs);
	const int y0 = (int)floorf(rect.y() * ys);
	const int x1 = (int)ceilf((rect.x() + rect.width()) * xs);
	const int y1 = (int)ceilf((rect.y() + rect.height()) * ys);
	glScissor(x0, m_surface_height - y1, std::max(0, x1 - x0), std::max(0, y1 - y0));
}

void gEGLDC::animOverlay() {
	if (!m_anim_running && m_fades.empty())
		return;

	glBindFramebuffer(GL_FRAMEBUFFER, 0);
	glViewport(0, 0, m_surface_width, m_surface_height);
	glEnable(GL_SCISSOR_TEST);

	if (m_anim_running) {
		const double t = std::chrono::duration<double>(std::chrono::steady_clock::now() - m_anim_t0).count() / (double)m_anim_active.duration;
		if (t >= 1.0) {
			m_anim_running = false;
		} else {
			float alpha, x, y, w, h;
			animState(m_anim_active, m_anim_show, m_anim_rect, (float)t, alpha, x, y, w, h);
			overlayScissor(m_anim_region);
			animDrawFrame(alpha, x, y, w, h, m_anim_run_bg, m_anim_run_layer, m_anim_region, m_anim_rect);
		}
	}
	fadeDraw();

	glEnable(GL_BLEND);
	glViewport(0, 0, m_fbo_width, m_fbo_height);
	setGlScissor(eRect(0, 0, m_fbo_width, m_fbo_height));
}

void gEGLDC::animTick() {
	if (!animActive() || !isInitialized())
		return;
	// never present in the middle of a frame the main thread is still painting
	if (m_anim_pending)
		return;
	if (m_frame_open && std::chrono::steady_clock::now() - m_last_op < std::chrono::milliseconds(40))
		return;
	flip();
}

void gEGLDC::fadeClear() {
	for (size_t i = 0; i < m_fades.size(); ++i) {
		if (m_fades[i].tex)
			glDeleteTextures(1, &m_fades[i].tex);
	}
	m_fades.clear();
}

void gEGLDC::fadeBegin(const eRect &area, float seconds) {
	if (!m_fbo || m_fbo_width <= 0 || m_fbo_height <= 0 || seconds <= 0.0f || m_anim_pending || m_anim_running)
		return;
	const eRect c = area & eRect(0, 0, m_fbo_width, m_fbo_height);
	if (c.width() <= 0 || c.height() <= 0)
		return;
	if ((long)c.width() * (long)c.height() > ((long)m_fbo_width * (long)m_fbo_height) / 4)
		return;
	flushBlitBatch();
	flushTextBatch();
	for (size_t i = 0; i < m_fades.size();) {
		const eRect old = m_fades[i].rect;
		if (old.x() == c.x() && old.y() == c.y() && old.width() == c.width() && old.height() == c.height()) {
			if (m_fades[i].tex)
				glDeleteTextures(1, &m_fades[i].tex);
			m_fades.erase(m_fades.begin() + i);
		} else {
			++i;
		}
	}
	if (m_fades.size() >= 8)
		return;
	FadeItem f;
	f.rect = c;
	f.start = std::chrono::steady_clock::now();
	f.duration = seconds;
	glGenTextures(1, &f.tex);
	glBindTexture(GL_TEXTURE_2D, f.tex);
	glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, c.width(), c.height(), 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
	glCopyTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, c.x(), m_fbo_height - (c.y() + c.height()), c.width(), c.height());
	m_fades.push_back(f);
}

void gEGLDC::fadeDraw() {
	if (m_fades.empty() || !m_fbo)
		return;
	const std::chrono::steady_clock::time_point now = std::chrono::steady_clock::now();
	glEnable(GL_SCISSOR_TEST);
	glEnable(GL_BLEND);
	setAlphaBlendMode(true);
	for (size_t i = 0; i < m_fades.size();) {
		FadeItem &f = m_fades[i];
		const float t = std::chrono::duration<float>(now - f.start).count() / f.duration;
		if (t >= 1.0f) {
			if (f.tex)
				glDeleteTextures(1, &f.tex);
			m_fades.erase(m_fades.begin() + i);
			continue;
		}
		overlayScissor(f.rect);
		const float x = (float)f.rect.x();
		const float y = (float)f.rect.y();
		const float w = (float)f.rect.width();
		const float h = (float)f.rect.height();
		const float q[24] = {
			x, y, 0.0f, 1.0f,
			x + w, y, 1.0f, 1.0f,
			x, y + h, 0.0f, 0.0f,
			x + w, y, 1.0f, 1.0f,
			x + w, y + h, 1.0f, 0.0f,
			x, y + h, 0.0f, 0.0f
		};
		m_texture_shader.drawBatch(q, 6, f.tex, 1.0f - t);
		++i;
	}
}

void gEGLDC::flip() {
	e2eglDbgRefresh();
	static int s_trace_flips = 0;
	const bool trace_flip = s_trace_flips < 5;
	if (trace_flip) {
		++s_trace_flips;
		eDebug("[gEGLDC] trace flip begin fbo=%u es3=%d pixmap=%d", (unsigned)m_fbo, (int)gles::isGLES3(), (int)m_pixmap_surface);
	}
	if (m_fbo && s_cap_req.load())
		e2eglCaptureFrame(m_fbo, m_fbo_width, m_fbo_height, !m_pixmap_surface);
	if (isInitialized() && m_egl_display != EGL_NO_DISPLAY && m_egl_surfaces[m_render_page] != EGL_NO_SURFACE) {
#ifdef HAVE_GLES3
		if (m_fbo && gles::isGLES3()) {
			glBindFramebuffer(GL_READ_FRAMEBUFFER, m_fbo);
			glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);
			glDisable(GL_SCISSOR_TEST);
			glBlitFramebuffer(0, 0, m_fbo_width, m_fbo_height,
			                  0, 0, m_surface_width, m_surface_height,
			                  GL_COLOR_BUFFER_BIT, GL_LINEAR);
			glEnable(GL_SCISSOR_TEST);
			animOverlay();
			m_anim_clean_pending = false;
		} else
#endif
		if (m_fbo) {
			// GLES2 context: glBlitFramebuffer() does not exist there, present the FBO with a textured quad
			glBindFramebuffer(GL_FRAMEBUFFER, 0);
			glViewport(0, 0, m_surface_width, m_surface_height);
			glDisable(GL_SCISSOR_TEST);
			glDisable(GL_BLEND);
			const float fw = (float)m_width;
			const float fh = (float)m_height;
			const float fbo_quad[24] = {
				0.0f, 0.0f, 0.0f, 1.0f,
				0.0f, fh, 0.0f, 0.0f,
				fw, 0.0f, 1.0f, 1.0f,
				fw, 0.0f, 1.0f, 1.0f,
				0.0f, fh, 0.0f, 0.0f,
				fw, fh, 1.0f, 0.0f
			};
			if (!m_pixmap_surface) {
				m_texture_shader.setSwapRB(true);
				m_texture_shader.setUnpremultiply(true);
			}
			m_texture_shader.drawBatch(fbo_quad, 6, m_fbo_texture, 1.0f);
			if (!m_pixmap_surface) {
				m_texture_shader.setUnpremultiply(false);
				m_texture_shader.setSwapRB(false);
			}
			glEnable(GL_BLEND);
			glEnable(GL_SCISSOR_TEST);
			glViewport(0, 0, m_fbo_width, m_fbo_height);
		}
		// eglSwapBuffers() is only defined for window surfaces; a pixmap-surface
		// platform (Dreambox) presents via the provider instead - see
		// presentPixmap(). m_render_page is the page this frame was just
		// rendered into (see tryInitEGL()'s initial value and the rotation
		// below).
		if (trace_flip)
			eDebug("[gEGLDC] trace flip fbo presented");
		if (m_pixmap_surface) {
			int shown_page = m_render_page;
			m_window_provider->presentPixmap(shown_page);

			if (m_page_count > 1) {
				// Rotate to the next page for the *next* frame's rendering -
				// never re-render into the page we just told the provider to
				// show. This is what actually makes rendering happen
				// off-screen instead of visibly drawing into live scanout
				// memory (the single-page behavior this replaces rendered
				// directly into whatever the display was concurrently
				// showing, so any frame slower than one vblank was visibly
				// drawn on screen mid-frame no matter how few GL draw calls
				// it took).
				m_render_page = (m_render_page + 1) % m_page_count;

				// Seed the new back buffer with what's now actually on screen
				// (shown_page) before any of the next frame's opcodes run -
				// needed because the compositor above only redraws dirty
				// regions, an assumption that only holds if the render
				// target already reflects the previous frame. Prefer doing
				// this through the GL pipeline itself (gpuCopyPageContent(),
				// GLES3's glBlitFramebuffer against asymmetric draw/read
				// surfaces) over a plain CPU memcpy of the page's backing
				// memory (INativeWindowProvider::copyPageContent()): this
				// GPU's tile-based deferred renderer appears to track a
				// surface's content by what it last wrote through the GL
				// pipeline, not by re-reading the surface's backing memory
				// on demand, so a CPU memcpy that bypasses the GL pipeline
				// can be partially invisible to it on the next frame's
				// render into that same surface - the actual cause behind
				// an infobar that looked "half updated" with the memcpy
				// version despite the copied bytes being correct in memory.
				bool gpu_copied = false;
				bool seeded = false;
				if (m_fbo) {
					seeded = eglMakeCurrent(m_egl_display, m_egl_surfaces[m_render_page], m_egl_surfaces[m_render_page], m_egl_context);
				} else {
					gpu_copied = gpuCopyPageContent(shown_page, m_render_page);
					seeded = gpu_copied;
				}

				if (seeded) {
					// gpuCopyPageContent() already left draw=m_render_page
					// current (its read surface is stale/irrelevant now -
					// normal rendering opcodes never read from the
					// framebuffer). A render-target switch is not cheap on
					// this tile-based GPU (it has to resolve/flush whatever
					// was pending for the previous target), so don't pay for
					// a second one here just to "restore" a draw binding
					// that's already correct.
				} else {
					// GPU copy wasn't available or failed - draw is still
					// whatever it was before rotation (or in an unknown
					// state if gpuCopyPageContent()'s own eglMakeCurrent
					// partially failed). Explicitly bind the new page for
					// both draw and read before falling back to the CPU copy.
					if (!eglMakeCurrent(m_egl_display, m_egl_surfaces[m_render_page], m_egl_surfaces[m_render_page], m_egl_context)) {
						eDebug("[gEGLDC] eglMakeCurrent to page %d failed after flip: 0x%x", m_render_page, eglGetError());
						seeded = false;
					} else {
						m_window_provider->copyPageContent(shown_page, m_render_page);
						seeded = true;
					}
				}

				if (!seeded) {
					// Both the GL blit and the CPU-copy fallback failed to
					// seed the new page with shown_page's content. Every
					// draw opcode from here on only touches its own dirty
					// rect on the assumption the render target already
					// holds the previous frame - rendering into this
					// unseeded page now would bake whatever stale content
					// it happens to still have (e.g. an already-erased
					// spinner frame from `page_count` flips ago) back onto
					// the screen the next time rotation shows it again,
					// with no later event guaranteed to ever fully repaint
					// that specific page and clear it. Abandon the rotation
					// for this frame and go back to rendering into
					// shown_page instead: it was just presented, so it's
					// known to hold fully correct, current content. This
					// re-accepts the single-buffer tearing risk the
					// rotation above exists to avoid, but only for this one
					// rare failure frame - far better than a page that can
					// silently resurrect old content indefinitely.
					m_render_page = shown_page;
					if (!eglMakeCurrent(m_egl_display, m_egl_surfaces[shown_page], m_egl_surfaces[shown_page], m_egl_context))
						eDebug("[gEGLDC] eglMakeCurrent back to shown page %d failed: 0x%x", shown_page, eglGetError());
				}
			}
		} else {
			if (trace_flip)
				eDebug("[gEGLDC] trace flip before eglSwapBuffers");
			const auto swap_t0 = std::chrono::steady_clock::now();
			eglSwapBuffers(m_egl_display, m_egl_surfaces[0]);
			static long s_swap_us = 0;
			static int s_swap_n = 0;
			s_swap_us += (long)std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - swap_t0).count();
			if (++s_swap_n == 120) {
				eDebug("[gEGLDC] swap avg %ld us over 120 flips", s_swap_us / 120);
				s_swap_us = 0;
				s_swap_n = 0;
			}
			if (trace_flip)
				eDebug("[gEGLDC] trace flip after eglSwapBuffers");
		}
	}

	if (m_fbo) {
		glBindFramebuffer(GL_FRAMEBUFFER, m_fbo);
	}
}
