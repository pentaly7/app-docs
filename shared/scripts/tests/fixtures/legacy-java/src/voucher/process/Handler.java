package voucher.process;

import org.jpos.iso.ISOMsg;

public interface Handler {
    String handle(ISOMsg message) throws Exception;
}
