package voucher.net;

import java.net.ServerSocket;
import java.net.Socket;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.jpos.iso.*;
import voucher.Main;
import voucher.process.MessageJob;

public class Gateway implements ISORequestListener {
    private final Main app;
    private final int port;
    private final ExecutorService pool = Executors.newFixedThreadPool(8);

    public Gateway(Main app, int port) {
        this.app = app;
        this.port = port;
    }

    public void listen() {
        try (ServerSocket server = new ServerSocket(port)) {
            while (true) {
                Socket socket = server.accept();
                System.out.println("connected " + socket.getInetAddress());
            }
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    @Override
    public boolean process(ISOSource source, ISOMsg message) {
        pool.execute(new MessageJob(app, source, message));
        return true;
    }
}
