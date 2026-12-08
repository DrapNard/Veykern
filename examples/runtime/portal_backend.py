"""Guest-local XDG Desktop Portal implementation, backed by Veykern VSOCK.

Only single-file read imports and plain-text notifications are implemented.
No host bus, file descriptor, app identity, or arbitrary host command is exposed.
"""
import hashlib
import shutil
import socket
import sys
import threading
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import file_portal as transport

FILE='org.freedesktop.impl.portal.FileChooser'
NOTIFICATION='org.freedesktop.impl.portal.Notification'
REQUEST='org.freedesktop.impl.portal.Request'
BUS_NAME='org.freedesktop.impl.portal.desktop.veykern'
OBJECT='/org/freedesktop/portal/desktop'


def supported_open(options):
    return not any(bool(options.get(key,False)) for key in ('multiple','directory','choices'))


def notification_key(app_id,id_):
    # Guest names are untrusted presentation data. Scope IDs to this VM broker.
    return hashlib.sha256((str(app_id)+'\0'+str(id_)).encode()).hexdigest()


def main():
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    bus=dbus.SessionBus()
    name=dbus.service.BusName(BUS_NAME,bus=bus,do_not_queue=True)

    def async_run(work,done):
        def worker():
            try: result=work(); error=None
            except (OSError,ValueError,KeyError) as exc: result=None; error=exc
            GLib.idle_add(done,result,error)
        threading.Thread(target=worker,daemon=True).start()

    class Request(dbus.service.Object):
        def __init__(self,handle,reply,done):
            super().__init__(name,handle)
            self.reply=reply; self.done=done; self.finished=False
            self.cancelled=threading.Event()
            self.connection=None
            self.lock=threading.Lock()

        def import_file(self):
            with transport.connect() as conn:
                with self.lock:
                    if self.cancelled.is_set(): raise PermissionError('cancelled')
                    self.connection=conn
                try: return transport.receive(conn,'/tmp')
                finally:
                    with self.lock: self.connection=None

        def complete(self,result,error):
            if self.finished:
                if result is not None: shutil.rmtree(result.parent,ignore_errors=True)
                return False
            self.finished=True
            if error is not None:
                self.reply(dbus.UInt32(1 if isinstance(error,PermissionError) else 2),{})
            else:
                self.reply(dbus.UInt32(0),{'uris':dbus.Array([result.as_uri()],signature='s'),'writable':dbus.Boolean(False)})
            self.done(); self.remove_from_connection()
            return False

        @dbus.service.method(REQUEST,in_signature='',out_signature='')
        def Close(self):
            with self.lock:
                self.cancelled.set()
                if self.connection is not None:
                    try: self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
            self.complete(None,PermissionError('cancelled'))

    class Backend(dbus.service.Object):
        def __init__(self):
            super().__init__(name,OBJECT)
            self.active=False
            self.requests=set()
            self.pending_notifications=0

        @dbus.service.method('org.freedesktop.DBus.Properties',in_signature='ss',out_signature='v')
        def Get(self,interface,prop):
            values=self.GetAll(interface)
            if prop not in values: raise dbus.exceptions.DBusException('Unknown property',name='org.freedesktop.DBus.Error.UnknownProperty')
            return values[prop]

        @dbus.service.method('org.freedesktop.DBus.Properties',in_signature='s',out_signature='a{sv}')
        def GetAll(self,interface):
            if interface==FILE: return {'version':dbus.UInt32(1)}
            if interface==NOTIFICATION: return {'version':dbus.UInt32(1),'SupportedOptions':dbus.Dictionary({},signature='sv')}
            return {}

        @dbus.service.method(FILE,in_signature='osssa{sv}',out_signature='ua{sv}',async_callbacks=('reply','error'))
        def OpenFile(self,handle,app_id,parent,title,options,reply,error):
            if not supported_open(options) or self.active:
                reply(dbus.UInt32(2),{}); return
            self.active=True
            def done():
                self.active=False
                self.requests.discard(request)
            try: request=Request(handle,reply,done)
            except Exception:
                self.active=False; reply(dbus.UInt32(2),{}); return
            self.requests.add(request)
            async_run(request.import_file,request.complete)

        @dbus.service.method(FILE,in_signature='osssa{sv}',out_signature='ua{sv}')
        def SaveFile(self,handle,app_id,parent,title,options):
            # Host writeback requires a separate save transaction, not a read grant.
            return dbus.UInt32(2),{}

        @dbus.service.method(FILE,in_signature='osssa{sv}',out_signature='ua{sv}')
        def SaveFiles(self,handle,app_id,parent,title,options):
            return dbus.UInt32(2),{}

        def notify_async(self,request,fields,reply,error):
            if self.pending_notifications>=4:
                error(dbus.exceptions.DBusException('notification queue full',name='org.freedesktop.DBus.Error.LimitsExceeded')); return
            self.pending_notifications+=1
            def done(result,exc):
                self.pending_notifications-=1
                if exc: error(dbus.exceptions.DBusException(str(exc),name='org.freedesktop.DBus.Error.AccessDenied'))
                else: reply()
                return False
            async_run(lambda:transport.service_request(request,fields),done)

        @dbus.service.method(NOTIFICATION,in_signature='ssa{sv}',out_signature='',async_callbacks=('reply','error'))
        def AddNotification(self,app_id,id_,notification,reply,error):
            # Do not proxy guest icons, activation tokens, action buttons or arbitrary variants.
            self.notify_async(transport.NOTIFY,{'id':notification_key(app_id,id_),
                'title':str(notification.get('title','Notification')),'body':str(notification.get('body',''))},reply,error)

        @dbus.service.method(NOTIFICATION,in_signature='ss',out_signature='',async_callbacks=('reply','error'))
        def RemoveNotification(self,app_id,id_,reply,error):
            self.notify_async(transport.REMOVE,{'id':notification_key(app_id,id_)},reply,error)

    backend=Backend()
    GLib.MainLoop().run()


if __name__=='__main__': main()
