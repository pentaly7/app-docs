package voucher.process;

import org.jpos.iso.ISOMsg;
import org.jpos.iso.ISOSource;
import voucher.Codes;
import voucher.Main;

public class MessageJob implements Runnable, Codes {
    private final Main app;
    private final ISOSource source;
    private final ISOMsg message;

    public MessageJob(Main app, ISOSource source, ISOMsg message) {
        this.app = app;
        this.source = source;
        this.message = message;
    }

    @Override
    public void run() {
        try {
            switch (message.getMTI()) {
                case REVERSAL:
                case "0420": {
                    app.getDb().cancel(message.getString(37));
                    reply("00");
                    break;
                }
                case REDEEM: {
                    Handler handler = new HandlerLoader(app.getDb()).find(message.getString(3));
                    reply(handler.handle(message));
                    break;
                }
                case ECHO:
                    reply("00");
                    break;
                default:
                    reply("12");
            }
        } catch (Exception e) {
            // "insert into NOT_A_TABLE" in a comment is not SQL
            System.err.println("select a message from the list: " + e.getMessage());
        }
    }

    private void reply(String code) throws Exception {
        message.set(39, code);
        message.setResponseMTI();
        source.send(message);
    }
}
