/* Measurement only: ask for presentation feedback on pictures whose client does not.
 *
 * GTK 4 puts offloaded video on a subsurface and requests wp_presentation
 * feedback only for its main window, so the pictures have no presented times.
 * Preloaded into a player, this adds one wp_presentation.feedback request to
 * each wl_surface.commit that carries none of the client's own, from the first
 * buffer on. Commits without a buffer need it too: GTK follows every picture
 * with one, and Mutter then drops the picture commit's feedback although the
 * picture is shown. parse_wayland_debug.py joins them into one result. It uses the wp_presentation object the client bound, and leaves
 * the feedback on that object's queue: libwayland writes an event to
 * WAYLAND_DEBUG only when the client dispatches it. Where several are bound,
 * the one sharing the surface's queue is used. Never install or ship it.
 *
 * CADENCE_FEEDBACK_ALL=1 also adds one where the client has its own, to check
 * that both report the same time.
 *
 * cc -shared -fPIC -O2 -Wall -Wextra -Werror -o feedback_shim.so \
 *    feedback_shim.c -lwayland-client
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <wayland-client.h>

enum { SURFACE_DESTROY = 0, SURFACE_ATTACH = 1, SURFACE_COMMIT = 6 };
enum { PRESENTATION_DESTROY = 0, PRESENTATION_FEEDBACK = 1 };
enum { SLOTS = 256, MAX_ARGS = 20 };

typedef struct wl_proxy *(*MarshalArray) (struct wl_proxy *, uint32_t,
    const struct wl_interface *, uint32_t, uint32_t, union wl_argument *);

static const struct wl_interface *feedback_types[7] = { &wl_output_interface };
static const struct wl_interface *no_types[7];
static const struct wl_message feedback_events[] = {
  {"sync_output", "o", feedback_types},
  {"presented", "uuuuuuu", no_types},
  {"discarded", "", no_types},
};
static const struct wl_interface feedback_interface = {
  "wp_presentation_feedback", 1, 0, NULL, 3, feedback_events
};

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
/* Keyed by object id: Mesa commits through a wrapper proxy, so one surface has
 * several proxies. Id 0 marks a free slot. */
static struct { struct wl_display *display; uint32_t id; int has_picture, requested; } surfaces[SLOTS];
static struct { struct wl_display *display; struct wl_proxy *proxy; } presentations[8];

static MarshalArray
real_marshal (void)
{
  static MarshalArray real;
  if (!real)
    real = (MarshalArray) dlsym (RTLD_NEXT, "wl_proxy_marshal_array_flags");
  return real;
}

static void sync_output (void *d, struct wl_proxy *p, struct wl_output *o) { (void) d; (void) p; (void) o; }
static void
presented (void *d, struct wl_proxy *p, uint32_t a, uint32_t b, uint32_t c,
    uint32_t e, uint32_t f, uint32_t g, uint32_t h)
{
  (void) d; (void) a; (void) b; (void) c; (void) e; (void) f; (void) g; (void) h;
  wl_proxy_destroy (p);
}
static void discarded (void *d, struct wl_proxy *p) { (void) d; wl_proxy_destroy (p); }
static void (*const listener[]) (void) = {
  (void (*) (void)) sync_output, (void (*) (void)) presented, (void (*) (void)) discarded
};

static int
slot_of (struct wl_proxy *surface, int create)
{
  struct wl_display *display = wl_proxy_get_display (surface);
  uint32_t id = wl_proxy_get_id (surface);
  int spare = -1;
  for (int i = 0; i < SLOTS; i++) {
    if (surfaces[i].id == id && surfaces[i].display == display) return i;
    if (!surfaces[i].id && spare < 0) spare = i;
  }
  if (create && spare >= 0) {
    surfaces[spare].display = display;
    surfaces[spare].id = id;
    surfaces[spare].has_picture = surfaces[spare].requested = 0;
    return spare;
  }
  return -1;
}

static void
request_feedback (struct wl_proxy *surface)
{
  struct wl_proxy *presentation = NULL;
  struct wl_display *display = wl_proxy_get_display (surface);
  for (unsigned i = 0; i < sizeof presentations / sizeof *presentations; i++)
    if (presentations[i].proxy && presentations[i].display == display &&
        (!presentation ||
         wl_proxy_get_queue (presentations[i].proxy) == wl_proxy_get_queue (surface)))
      presentation = presentations[i].proxy;
  if (!presentation) return;
  union wl_argument args[2] = { {.o = (struct wl_object *) surface}, {.o = NULL} };
  struct wl_proxy *feedback = real_marshal () (presentation, PRESENTATION_FEEDBACK,
      &feedback_interface, wl_proxy_get_version (presentation), 0, args);
  if (feedback)
    wl_proxy_add_listener (feedback, (void (**) (void)) listener, NULL);
}

struct wl_proxy *
wl_proxy_marshal_array_flags (struct wl_proxy *proxy, uint32_t opcode,
    const struct wl_interface *interface, uint32_t version, uint32_t flags,
    union wl_argument *args)
{
  const char *class = wl_proxy_get_class (proxy);
  int is_surface = !strcmp (class, "wl_surface");
  int is_presentation = !strcmp (class, "wp_presentation");
  int add = 0;

  if (is_surface || is_presentation) {
    pthread_mutex_lock (&lock);
    if (is_surface && opcode == SURFACE_ATTACH) {
      int i = slot_of (proxy, 1);
      if (i >= 0) surfaces[i].has_picture = args[0].o != NULL;
    } else if (is_surface && opcode == SURFACE_COMMIT) {
      int i = slot_of (proxy, 0);
      if (i >= 0) {
        const char *all = getenv ("CADENCE_FEEDBACK_ALL");
        add = surfaces[i].has_picture && (!surfaces[i].requested || (all && *all == '1'));
        surfaces[i].requested = 0;
      }
    } else if (is_surface && opcode == SURFACE_DESTROY) {
      int i = slot_of (proxy, 0);
      if (i >= 0) surfaces[i].id = 0;
    } else if (is_presentation && opcode == PRESENTATION_FEEDBACK) {
      int i = slot_of ((struct wl_proxy *) args[0].o, 1);
      if (i >= 0) surfaces[i].requested = 1;
    } else if (is_presentation && opcode == PRESENTATION_DESTROY) {
      for (unsigned i = 0; i < sizeof presentations / sizeof *presentations; i++)
        if (presentations[i].proxy == proxy) presentations[i].proxy = NULL;
    }
    if (add) request_feedback (proxy);
    pthread_mutex_unlock (&lock);
  }

  struct wl_proxy *result = real_marshal () (proxy, opcode, interface, version, flags, args);
  if (result && interface && !strcmp (interface->name, "wp_presentation")) {
    pthread_mutex_lock (&lock);
    for (unsigned i = 0; i < sizeof presentations / sizeof *presentations; i++)
      if (!presentations[i].proxy) {
        presentations[i].proxy = result;
        presentations[i].display = wl_proxy_get_display (result);
        break;
      }
    pthread_mutex_unlock (&lock);
  }
  return result;
}

/* The variadic form most generated client code calls. */
struct wl_proxy *
wl_proxy_marshal_flags (struct wl_proxy *proxy, uint32_t opcode,
    const struct wl_interface *interface, uint32_t version, uint32_t flags, ...)
{
  union wl_argument args[MAX_ARGS];
  const char *signature = wl_proxy_get_interface (proxy)->methods[opcode].signature;
  va_list ap;
  int n = 0;

  va_start (ap, flags);
  for (const char *s = signature; *s && n < MAX_ARGS; s++) {
    switch (*s) {
      case 'i': args[n++].i = va_arg (ap, int32_t); break;
      case 'u': args[n++].u = va_arg (ap, uint32_t); break;
      case 'f': args[n++].f = va_arg (ap, wl_fixed_t); break;
      case 's': args[n++].s = va_arg (ap, const char *); break;
      case 'o': args[n++].o = va_arg (ap, struct wl_object *); break;
      case 'n': args[n++].o = va_arg (ap, struct wl_object *); break;
      case 'a': args[n++].a = va_arg (ap, struct wl_array *); break;
      case 'h': args[n++].h = va_arg (ap, int32_t); break;
      default: break;           /* '?' and version digits */
    }
  }
  va_end (ap);
  return wl_proxy_marshal_array_flags (proxy, opcode, interface, version, flags, args);
}
