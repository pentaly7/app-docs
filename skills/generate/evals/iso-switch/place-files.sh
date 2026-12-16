#!/usr/bin/env bash
# A small Java ISO 8583 switch: routing partly in a switch on MTI + DE 3, partly in the TRX_ROUTE table.
set -eu
git init -q -b main
git config user.name "Sample Author"
git config user.email "author@example.com"
git remote add origin git@gitlab.example.com:switching/h2h-switch.git
P=src/main/java/id/example/switching
mkdir -p "$P/handler" db/ddl db/export
cat > pom.xml <<'X'
<project><modelVersion>4.0.0</modelVersion><groupId>id.example</groupId><artifactId>h2h-switch</artifactId><version>1.0</version>
<dependencies><dependency><groupId>org.jpos</groupId><artifactId>jpos</artifactId><version>2.1.9</version></dependency>
<dependency><groupId>com.oracle.database.jdbc</groupId><artifactId>ojdbc8</artifactId><version>21.9.0.0</version></dependency></dependencies></project>
X
cat > "$P/Router.java" <<'X'
package id.example.switching;

import id.example.switching.handler.*;
import java.sql.*;
import java.util.*;
import org.jpos.iso.ISOMsg;

/** Routes a request by MTI and processing code (DE 3). Purchases and bill payments that are not in the
 *  switch below are routed by the TRX_ROUTE table, loaded at startup and on POST /admin/reload-routes. */
public class Router {
    private final Map<String, String> routes = new HashMap<>();
    private final DataSource ds;

    public Router(DataSource ds) { this.ds = ds; reload(); }

    public synchronized void reload() {
        routes.clear();
        try (Connection c = ds.getConnection();
             ResultSet rs = c.createStatement().executeQuery("SELECT MTI, PROC_CODE, HANDLER_CLASS FROM TRX_ROUTE WHERE ACTIVE = 'Y'")) {
            while (rs.next()) routes.put(rs.getString(1) + "/" + rs.getString(2), rs.getString(3));
        } catch (SQLException e) { throw new IllegalStateException("cannot load TRX_ROUTE", e); }
    }

    public ISOMsg route(ISOMsg req) throws Exception {
        String mti = req.getMTI();
        String proc = req.getString(3);
        switch (mti + "/" + proc) {
            case "0200/011000": return new BalanceInquiry(ds).handle(req);
            case "0200/401000": return new Transfer(ds).handle(req);
            case "0200/381000": return new BillPayment(ds).handle(req);
            case "0200/371000": return new BillInquiry(ds).handle(req);
            case "0200/501000": return new Purchase(ds).handle(req);
            case "0200/301000": return new Purchase(ds).handle(req);
            case "0200/341000": return new Transfer(ds).handle(req);
            case "0200/391000": return new BillPayment(ds).handle(req);
            case "0200/361000": return new BillInquiry(ds).handle(req);
            case "0400/401000": return new Reversal(ds).handle(req);
            case "0400/381000": return new Reversal(ds).handle(req);
            case "0800/990000": return Echo.handle(req);
            case "0800/001000": return SignOn.handle(req);
            default:
                String cls = routes.get(mti + "/" + proc);
                if (cls == null) { req.set(39, "12"); return req; }
                return ((Handler) Class.forName(cls).getConstructor(DataSource.class).newInstance(ds)).handle(req);
        }
    }
}
X
cat > "$P/handler/Handler.java" <<'X'
package id.example.switching.handler;
import org.jpos.iso.ISOMsg;
public interface Handler { ISOMsg handle(ISOMsg req) throws Exception; }
X
for h in BalanceInquiry Transfer BillInquiry Purchase Reversal TopUp Cashout; do
cat > "$P/handler/$h.java" <<X
package id.example.switching.handler;
import java.sql.*;
import javax.sql.DataSource;
import org.jpos.iso.ISOMsg;
public class $h implements Handler {
    private final DataSource ds;
    public $h(DataSource ds) { this.ds = ds; }
    public ISOMsg handle(ISOMsg req) throws Exception {
        try (Connection c = ds.getConnection()) {
            PreparedStatement ps = c.prepareStatement("INSERT INTO TRX_LOG (STAN, MTI, PROC_CODE, AMOUNT, RC) VALUES (?, ?, ?, ?, ?)");
            ps.setString(1, req.getString(11)); ps.setString(2, req.getMTI()); ps.setString(3, req.getString(3));
            ps.setLong(4, Long.parseLong(req.getString(4))); ps.setString(5, "00"); ps.executeUpdate();
        }
        req.setResponseMTI(); req.set(39, "00"); return req;
    }
}
X
done
cat > "$P/handler/BillPayment.java" <<'X'
package id.example.switching.handler;
import java.sql.*;
import javax.sql.DataSource;
import org.jpos.iso.ISOMsg;
/** Pays a bill at the biller named by DE 48's first 4 characters; the PIN block is translated under the biller's ZPK. */
public class BillPayment implements Handler {
    private final DataSource ds;
    public BillPayment(DataSource ds) { this.ds = ds; }
    public ISOMsg handle(ISOMsg req) throws Exception {
        String billerCode = req.getString(48).substring(0, 4);
        try (Connection c = ds.getConnection()) {
            PreparedStatement ps = c.prepareStatement("SELECT HOST, PORT, ZPK, STATUS FROM BILLER WHERE BILLER_CODE = ?");
            ps.setString(1, billerCode);
            ResultSet rs = ps.executeQuery();
            if (!rs.next() || !"A".equals(rs.getString("STATUS"))) { req.set(39, "92"); return req; }   // A = active, S = suspended
            // forward to rs.getString("HOST"):rs.getInt("PORT"), PIN translated under ZPK; timeout → 0400 reversal by Reversal
        }
        req.setResponseMTI(); req.set(39, "00"); return req;
    }
}
X
cat > "$P/AdminServer.java" <<'X'
package id.example.switching;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
public class AdminServer {
    public static void start(Router router) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress(8089), 0);
        server.createContext("/admin/reload-routes", ex -> {
            if (!"POST".equals(ex.getRequestMethod())) { ex.sendResponseHeaders(405, -1); return; }
            router.reload();
            ex.sendResponseHeaders(204, -1);
        });
        server.start();
    }
}
X
cat > "$P/Echo.java" <<'X'
package id.example.switching;
import org.jpos.iso.ISOMsg;
public class Echo { public static ISOMsg handle(ISOMsg req) throws Exception { req.setResponseMTI(); req.set(39, "00"); return req; } }
X
cat > "$P/SignOn.java" <<'X'
package id.example.switching;
import org.jpos.iso.ISOMsg;
public class SignOn { public static ISOMsg handle(ISOMsg req) throws Exception { req.setResponseMTI(); req.set(39, "00"); return req; } }
X
cat > db/ddl/schema.sql <<'X'
CREATE TABLE BILLER (BILLER_CODE VARCHAR2(4) PRIMARY KEY, NAME VARCHAR2(60) NOT NULL, HOST VARCHAR2(60) NOT NULL,
  PORT NUMBER(5) NOT NULL, ZPK VARCHAR2(48) NOT NULL, STATUS CHAR(1) DEFAULT 'A' NOT NULL);
CREATE TABLE TRX_ROUTE (MTI CHAR(4), PROC_CODE CHAR(6), HANDLER_CLASS VARCHAR2(200) NOT NULL, ACTIVE CHAR(1) DEFAULT 'Y' NOT NULL,
  PRIMARY KEY (MTI, PROC_CODE));
CREATE TABLE TRX_LOG (ID NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, STAN CHAR(6), MTI CHAR(4), PROC_CODE CHAR(6), AMOUNT NUMBER(15),
  RC CHAR(2), BILLER_CODE VARCHAR2(4) REFERENCES BILLER(BILLER_CODE));
X
cat > db/export/trx_route.csv <<'X'
MTI,PROC_CODE,HANDLER_CLASS,ACTIVE
0200,171000,id.example.switching.handler.TopUp,Y
0200,011100,id.example.switching.handler.Cashout,Y
0400,171000,id.example.switching.handler.Reversal,Y
X
git add -A
GIT_AUTHOR_DATE="2026-12-01T09:00:00+07:00" GIT_COMMITTER_DATE="2026-12-01T09:00:00+07:00" git commit -q -m "h2h-switch: routing, billers"
