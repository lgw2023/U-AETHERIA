CREATE TABLE pet_outfits (
    character_id TEXT NOT NULL REFERENCES characters(id),
    profile_id TEXT NOT NULL CHECK(profile_id = 'desktop-pet'),
    generation INTEGER NOT NULL CHECK(generation > 0),
    active TEXT,
    PRIMARY KEY(character_id, profile_id)
);
