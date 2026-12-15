DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'library_app_user'
    ) THEN
        CREATE ROLE library_app_user
            LOGIN
            PASSWORD :'app_password';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'lib_role_admin'
    ) THEN
        CREATE ROLE lib_role_admin NOLOGIN;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'lib_role_librarian'
    ) THEN
        CREATE ROLE lib_role_librarian NOLOGIN;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'lib_role_reader'
    ) THEN
        CREATE ROLE lib_role_reader NOLOGIN;
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM PUBLIC;

GRANT USAGE ON SCHEMA public TO
    library_app_user,
    lib_role_admin,
    lib_role_librarian,
    lib_role_reader;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

-- роль читателя (просмотр каталога и бронирований)
GRANT SELECT ON
    publisher,
    author,
    edition,
    edition_author,
    storage_location,
    book_copy,
    reservation
TO lib_role_reader;

GRANT INSERT, UPDATE ON reservation TO lib_role_reader;

-- роль библиотекаря (каталог, читатели/билеты, выдачи, бронирования, штрафы, поступления)
GRANT SELECT, INSERT, UPDATE ON
    publisher,
    author,
    edition,
    edition_author,
    storage_location,
    supplier,
    supply,
    book_copy,
    reader,
    library_card,
    employee,
    loan,
    reservation,
    fine
TO lib_role_librarian;

GRANT SELECT ON app_user TO lib_role_librarian;

-- роль администратора (полный доступ)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public
TO lib_role_admin;

-- права на последовательности
GRANT USAGE, SELECT ON SEQUENCE reservation_id_seq
TO lib_role_reader;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public
TO lib_role_librarian, lib_role_admin;

GRANT lib_role_admin, lib_role_librarian, lib_role_reader
TO library_app_user;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public
TO library_app_user;
