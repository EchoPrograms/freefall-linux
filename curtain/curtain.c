// Use Hyprland's output color matrix, downstream from normal desktop capture.
// The manager is exclusive. Disconnecting restores the identity matrix.
#include <wayland-client.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "idle.h"

static struct wl_proxy *manager;
static struct wl_output *panel;
static struct wl_seat *seat;
static struct ext_idle_notifier_v1 *notifier;
static int blocked, armed;
static const char *wanted;  // Output to black out. Without one, the first built-in screen.
static const struct wl_interface *types[10] = { &wl_output_interface };
static const struct wl_message requests[] = {
    {"set_ctm_for_output", "offfffffff", types}, {"commit", "", NULL}, {"destroy", "", NULL}
};
static const struct wl_message events[] = {{"blocked", "2", NULL}};
static const struct wl_interface ctm = {"hyprland_ctm_control_manager_v1", 2, 3, requests, 1, events};
static void busy(void *data, struct wl_proxy *proxy) { blocked = 1; }
static void (*listener[])(void) = {(void (*)(void))busy};
static void output_name(void *data, struct wl_output *o, const char *name) {
    if (wanted ? !strcmp(name,wanted) :
        !panel && (!strncmp(name,"eDP",3) || !strncmp(name,"LVDS",4) || !strncmp(name,"DSI",3))) panel = o;
}
static void geometry(void *d,struct wl_output *o,int x,int y,int w,int h,int s,const char *a,const char *b,int t){}
static void mode(void *d,struct wl_output *o,unsigned f,int w,int h,int r){}
static void done(void *d,struct wl_output *o){}
static void scale(void *d,struct wl_output *o,int s){}
static void desc(void *d,struct wl_output *o,const char *s){}
static const struct wl_output_listener outputs = {geometry,mode,done,scale,output_name,desc};
static void add(void *d, struct wl_registry *r, uint32_t id, const char *name, uint32_t v) {
    if (!strcmp(name,"wl_output") && v>=4)
        wl_output_add_listener(wl_registry_bind(r,id,&wl_output_interface,4),&outputs,NULL);
    if (!strcmp(name,"wl_seat") && !seat) seat=wl_registry_bind(r,id,&wl_seat_interface,1);
    if (!strcmp(name,ctm.name) && v>=2) {
        manager=wl_registry_bind(r,id,&ctm,2);
        wl_proxy_add_listener(manager,listener,NULL);
    }
    if (!strcmp(name,"ext_idle_notifier_v1") && v>=2)
        notifier=wl_registry_bind(r,id,&ext_idle_notifier_v1_interface,2);
}
static void removed(void *d,struct wl_registry *r,uint32_t id){}
static const struct wl_registry_listener registry={add,removed};
static void idle(void *d, struct ext_idle_notification_v1 *n) {
    if (!armed) {armed=1; puts("ready");}
}
static void resumed(void *d, struct ext_idle_notification_v1 *n) {puts("activity");}
static const struct ext_idle_notification_v1_listener watch={idle,resumed};
int main(int argc, char **argv) {
    if (argc>1) wanted=argv[1];
    setbuf(stdout,NULL);
    struct wl_display *display=wl_display_connect(NULL);
    if (!display) return 1;
    wl_registry_add_listener(wl_display_get_registry(display),&registry,NULL);
    if (wl_display_roundtrip(display)<0 || wl_display_roundtrip(display)<0) return 2;
    if (!panel || !manager || blocked || !notifier || !seat) {
        fprintf(stderr,"panel=%d manager=%d busy=%d notifier=%d seat=%d\n",!!panel,!!manager,blocked,!!notifier,!!seat);
        return 3;
    }
    struct ext_idle_notification_v1 *n=ext_idle_notifier_v1_get_input_idle_notification(notifier,10,seat);
    ext_idle_notification_v1_add_listener(n,&watch,NULL);
    wl_proxy_marshal(manager,0,panel,0,0,0,0,0,0,0,0,0);
    wl_proxy_marshal(manager,1);
    if (wl_display_roundtrip(display)<0 || blocked) return 4;
    while (wl_display_dispatch(display)>=0) {}
    return 5;
}
