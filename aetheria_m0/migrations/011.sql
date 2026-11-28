CREATE TABLE service_operations (
    serial INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    host_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('service_review','service_apply','service_disable')),
    digest TEXT NOT NULL,
    result TEXT NOT NULL,
    UNIQUE(owner_id,host_id,request_key)
);
