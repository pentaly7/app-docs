"""Tests for ddl.py: the tables that SQL files of four databases leave behind, with every column.

    python3 -m unittest discover -s plugins/app-docs/shared/scripts/tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddl import ForeignKey, read_ddl, table_key, why_not_only_structure  # noqa: E402

ORACLE = """
CREATE TABLE "APP"."TXN_LOG"
   (    "TRANSID" VARCHAR2(30 BYTE) NOT NULL ENABLE,
        "AMOUNT" NUMBER(18,2) DEFAULT 0,
        "KEY" VARCHAR2(10),
        "NOTE" VARCHAR2(200) DEFAULT 'a;b, (c)',  -- a comment; with a semicolon
        "CREATED" TIMESTAMP (6) WITH TIME ZONE DEFAULT SYSTIMESTAMP,
         CONSTRAINT "PK_TXN" PRIMARY KEY ("TRANSID") USING INDEX PCTFREE 10 TABLESPACE "USERS" ENABLE
   ) SEGMENT CREATION IMMEDIATE TABLESPACE "USERS" ;
/
ALTER TABLE APP.TXN_LOG ADD (CHANNEL CHAR(2) DEFAULT '\\', PRODUCT_ID NUMBER(10));
ALTER TABLE APP.TXN_LOG MODIFY (AMOUNT NUMBER(20,2), CHANNEL NOT NULL);
CREATE GLOBAL TEMPORARY TABLE TMP_REPORT (ID NUMBER) ON COMMIT DELETE ROWS;
CREATE INDEX IX_TXN ON TXN_LOG (AMOUNT);
COMMENT ON TABLE TXN_LOG IS 'It''s a log';
"""
POSTGRES = """
SET search_path = public;
CREATE TABLE IF NOT EXISTS public.payments (
    id bigserial PRIMARY KEY,
    order_id character varying(40) NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    price double precision CHECK (price > 0),
    tags text[] DEFAULT '{}'::text[],
    at timestamp with time zone DEFAULT now(),
    UNIQUE (order_id, at)
);
CREATE TABLE orders (id varchar(40), merchant int, CONSTRAINT orders_pk PRIMARY KEY (id));
COPY public.payments (id, order_id) FROM stdin;
1	it's
\\.
ALTER TABLE ONLY public.orders ADD CONSTRAINT m_fk FOREIGN KEY (merchant) REFERENCES merchants;
ALTER TABLE public.orders OWNER TO app, ALTER COLUMN id TYPE varchar(60), ADD COLUMN IF NOT EXISTS status smallint;
"""
MYSQL = """
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `users` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `status` enum('new','it\\'s, ok') CHARACTER SET utf8 COLLATE utf8_bin DEFAULT 'new',
  `role_id` int unsigned DEFAULT NULL COMMENT 'see roles',
  PRIMARY KEY (`id`),
  KEY `ix_role` (`role_id`),
  CONSTRAINT `fk_role` FOREIGN KEY (`role_id`) REFERENCES `roles` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8;
ALTER TABLE users CHANGE role_id role int, ADD INDEX ix (id), DROP status;
"""
SQL_SERVER = """
CREATE TABLE [dbo].[Partner Fee](
    [Id] [int] IDENTITY(1,1) NOT NULL,
    [Amount] [decimal](18, 2) NULL,
 CONSTRAINT [PK_Fee] PRIMARY KEY CLUSTERED ([Id] ASC)
) ON [PRIMARY]
GO
ALTER TABLE [dbo].[Partner Fee] ADD Code varchar(5), Active bit
ALTER TABLE [dbo].[Partner Fee]  WITH CHECK ADD  CONSTRAINT [FK_Fee] FOREIGN KEY([Code]) REFERENCES [dbo].[Codes] ([Code])
GO
"""


def columns(schema, table):
    return [(c.name, c.type) for c in schema.tables[table].columns]


class ReadDdl(unittest.TestCase):
    def test_oracle(self):
        schema = read_ddl([ORACLE])
        self.assertEqual([("TRANSID", "VARCHAR2(30 BYTE)"), ("AMOUNT", "NUMBER(20,2)"), ("KEY", "VARCHAR2(10)"), ("NOTE", "VARCHAR2(200)"),
                          ("CREATED", "TIMESTAMP(6) WITH TIME ZONE"), ("CHANNEL", "CHAR(2)"), ("PRODUCT_ID", "NUMBER(10)")], columns(schema, "TXN_LOG"))
        self.assertEqual(("TRANSID",), schema.tables["TXN_LOG"].primary_key)
        self.assertEqual([False, True], [c.nullable for c in schema.tables["TXN_LOG"].columns[:2]])
        self.assertIn("TMP_REPORT", schema.tables)
        self.assertEqual([], schema.unread)

    def test_postgres(self):
        schema = read_ddl([POSTGRES])
        self.assertEqual([("id", "bigserial"), ("order_id", "character varying(40)"), ("price", "double precision"), ("tags", "text[]"),
                          ("at", "timestamp with time zone")], columns(schema, "PAYMENTS"))
        self.assertEqual((ForeignKey(("order_id",), "orders", ("id",)),), schema.tables["PAYMENTS"].foreign_keys)
        self.assertEqual([("id", "varchar(60)"), ("merchant", "int"), ("status", "smallint")], columns(schema, "ORDERS"))
        self.assertEqual((ForeignKey(("merchant",), "merchants", ()),), schema.tables["ORDERS"].foreign_keys)
        self.assertEqual([], schema.unread)

    def test_mysql(self):
        schema = read_ddl([MYSQL])
        self.assertEqual([("id", "int(11)"), ("role", "int")], columns(schema, "USERS"))
        self.assertEqual((ForeignKey(("role",), "roles", ("id",)),), schema.tables["USERS"].foreign_keys)
        self.assertEqual([], schema.unread)

    def test_sql_server(self):
        schema = read_ddl([SQL_SERVER])
        self.assertEqual([("Id", "int"), ("Amount", "decimal(18,2)"), ("Code", "varchar(5)"), ("Active", "bit")], columns(schema, "PARTNER FEE"))
        self.assertEqual((ForeignKey(("Code",), "dbo.Codes", ("Code",)),), schema.tables["PARTNER FEE"].foreign_keys)
        self.assertEqual([], schema.unread)

    def test_migrations_run_in_order_and_without_their_way_back(self):
        schema = read_ddl(["CREATE TABLE a (id int);\nCREATE TABLE old (id int);\n-- +goose Down\nDROP TABLE a;",
                           "ALTER TABLE a ADD COLUMN name text;\nALTER TABLE a RENAME TO b;\nDROP TABLE old;", "CREATE TABLE IF NOT EXISTS b (other int);"])
        self.assertEqual({"B": [("id", "int"), ("name", "text")]}, {key: columns(schema, key) for key in schema.tables})

    def test_what_cannot_be_read_is_named(self):
        schema = read_ddl(["CREATE TABLE copy AS SELECT * FROM a;\nCREATE TABLE a (id int);\nALTER TABLE nowhere ADD b int;\nALTER TABLE a FLY AWAY;\nALTER TABLE a_id_seq OWNER TO app;"])
        self.assertEqual(["CREATE TABLE copy", "ALTER TABLE nowhere", "ALTER TABLE a FLY"], [" ".join(text.split()[:n]) for text, n in zip(schema.unread, (3, 3, 4))])
        self.assertEqual(["A"], list(schema.tables))

    def test_one_table_has_one_key(self):
        self.assertEqual({"TXN_LOG"}, {table_key(name) for name in ("txn_log", "app.TXN_LOG", '"TXN_LOG"', "[dbo].[Txn_Log]")})


class Export(unittest.TestCase):
    def test_an_export_with_data_or_a_password_is_named(self):
        for text, why in ((ORACLE, None), (MYSQL, None), (POSTGRES, "COPY"), (ORACLE + "INSERT INTO TXN_LOG VALUES ('1');", "INSERT"),
                          (ORACLE + "CREATE TRIGGER t AFTER INSERT ON a FOR EACH ROW BEGIN\nINSERT INTO b VALUES (:NEW.id, 'x');\nEND;", None),
                          ("CREATE USER app IDENTIFIED BY secret;", "password"), ("CREATE ROLE app PASSWORD 'secret';", "password")):
            found = why_not_only_structure(text)
            self.assertTrue(found is None if why is None else why in found, (text[-60:], found))


if __name__ == "__main__":
    unittest.main()
