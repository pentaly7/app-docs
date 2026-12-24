package voucher.process;

import org.jpos.iso.ISOMsg;

public class BalanceHandler implements Handler {
    @Override
    public String handle(ISOMsg message) throws Exception {
        message.set(54, "0");
        return "00";
    }
}
